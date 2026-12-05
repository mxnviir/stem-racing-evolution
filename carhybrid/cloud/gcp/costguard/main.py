"""carhybrid cost guard for Google Cloud (owner 2026-12-05, DECISIONS Z28: "make the cost stop 200 USD").

The AWS guard's design (carhybrid/aws/costguard/handler.py, DECISIONS Z9), ported. A Cloud Run function called every
10 minutes by Cloud Scheduler (setup.sh). Google's billing data lags by hours and budgets only alert, so this keeps its
own ledger: every machine in the project accrues (time seen running) x (its catalog price: spot or on-demand, by
family and region, vCPU and RAM), and every disk accrues GB x its catalog rate x time until it is gone. The ledger is
gs://BUCKET/costguard/ledger.json. Estimate = BASE_USD + ledger x (1 + MARGIN) + MARGIN_USD.

At CAP_USD: every machine in the project is deleted (the project holds nothing else; its boot disk goes with it, the
run's checkpoints and results are in the bucket already) and gs://BUCKET/costguard/STOP is written. While STOP exists
every new machine is deleted the same way, and carhybrid/cloud/gcp/launch.sh refuses to launch. To resume: raise
CAP_USD (setup.sh) and delete STOP. DRY_RUN=1 reports what it would do and changes nothing.

Prices: the Cloud Billing Catalog, refreshed once a day into gs://BUCKET/costguard/prices.json. A machine or disk whose
price is not found is charged at FALLBACK rates above every family's on-demand price (an over-estimate, never under).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import urllib.parse

PROJECT = os.environ.get("PROJECT", "")
BUCKET = os.environ.get("BUCKET", "")
CAP = float(os.environ.get("CAP_USD", "200"))
BASE = float(os.environ.get("BASE_USD", "0"))
MARGIN = float(os.environ.get("MARGIN", "0.10"))
MARGIN_USD = float(os.environ.get("MARGIN_USD", "2"))
DRY = os.environ.get("DRY_RUN", "0") == "1"
FALLBACK_CORE, FALLBACK_RAM, FALLBACK_DISK = 0.06, 0.008, 0.20    # USD per vCPU-h, GB-h, GB-month
LEDGER, STOP, PRICES = "costguard/ledger.json", "costguard/STOP", "costguard/prices.json"
CE = "https://compute.googleapis.com/compute/v1/projects/{p}"
GS = "https://storage.googleapis.com/storage/v1/b/{b}/o/{o}"
GS_UP = "https://storage.googleapis.com/upload/storage/v1/b/{b}/o"
CATALOG = "https://cloudbilling.googleapis.com/v1/services/6F81-5844-456A/skus"
LIVE = {"PROVISIONING", "STAGING", "RUNNING", "STOPPING", "SUSPENDING", "REPAIRING"}
# machine-type prefix -> the family name in the catalog's descriptions
FAMILY = {"n2": "N2", "n2d": "N2D AMD", "n4": "N4", "n4d": "N4D", "m3": "M3 Memory-optimized", "c3d": "C3D",
          "c4d": "C4D", "c3": "C3", "e2": "E2", "c2d": "C2D", "m1": "Memory-optimized"}
DISK = {"pd-balanced": "Balanced PD Capacity", "pd-standard": "Storage PD Capacity", "pd-ssd": "SSD backed PD Capacity"}


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


class Store:
    """The bucket's few objects through the JSON API (S: a session with get/post/delete returning requests-like)."""

    def __init__(self, s, bucket):
        self.s, self.b = s, bucket

    def get(self, name):
        r = self.s.get(GS.format(b=self.b, o=urllib.parse.quote(name, safe="")), params={"alt": "media"})
        return r.text if r.status_code == 200 else None

    def put(self, name, text):
        r = self.s.post(GS_UP.format(b=self.b), params={"uploadType": "media", "name": name}, data=text.encode(),
                        headers={"Content-Type": "application/json"})
        r.raise_for_status()


def refresh_prices(s, st, now):
    """Spot and on-demand vCPU/RAM prices per family and region, and disk prices per type and region."""
    old = st.get(PRICES)
    if old:
        p = json.loads(old)
        if (now - _ts(p["fetched"])).total_seconds() < 86400:
            return p
    rx = re.compile(r"^(?:Spot Preemptible )?(.+?) Instance (Core|Ram) running in ")
    t, tok = {}, ""
    while True:
        q = {"pageSize": 5000, **({"pageToken": tok} if tok else {})}
        for i in range(6):
            r = s.get(CATALOG, params=q)
            if r.status_code in (429, 500, 502, 503):
                time.sleep(10 * (i + 1)); continue
            r.raise_for_status(); break
        d = r.json()
        for k in d.get("skus", []):
            u = k["category"].get("usageType"); desc = k["description"]
            try:
                pe = k["pricingInfo"][-1]["pricingExpression"]["tieredRates"][-1]["unitPrice"]
            except (KeyError, IndexError):
                continue
            usd = int(pe.get("units", 0)) + pe.get("nanos", 0) / 1e9
            m = rx.match(desc)
            if m and u in ("OnDemand", "Preemptible") and "Sole Tenancy" not in desc:
                for rg in k["serviceRegions"]:
                    t[f"{'SPOT' if u == 'Preemptible' else 'STANDARD'}|{m.group(1)}|{m.group(2)}|{rg}"] = usd
            for dk, dd in DISK.items():
                if desc.startswith(dd + " in ") and u == "OnDemand":
                    for rg in k["serviceRegions"]:
                        t[f"DISK|{dk}|{rg}"] = usd
        tok = d.get("nextPageToken")
        if not tok:
            break
    p = {"fetched": now.isoformat(), "rates": t}
    if not DRY:
        st.put(PRICES, json.dumps(p))
    return p


def machine_rate(rates, mtype, cpus, mem_gb, model, region):
    """USD/h of one machine; (rate, how) with how = 'catalog' or 'fallback'."""
    pre = mtype.split("-")[0]; fam = FAMILY.get(pre)
    if fam and "-custom-" in mtype:
        fam += " Custom"
    c = rates.get(f"{model}|{fam}|Core|{region}"); g = rates.get(f"{model}|{fam}|Ram|{region}")
    if c is None or g is None:
        return cpus * FALLBACK_CORE + mem_gb * FALLBACK_RAM, "fallback"
    return cpus * c + mem_gb * g, "catalog"


def _custom_size(mtype):
    m = re.search(r"-custom-(\d+)-(\d+)", mtype)
    return (int(m.group(1)), int(m.group(2)) / 1024) if m else None


def tick(s, now=None):
    now = now or _now(); st = Store(s, BUCKET); base = CE.format(p=PROJECT)
    L = json.loads(st.get(LEDGER) or '{"instances": {}, "disks": {}}')
    L.setdefault("instances", {}); L.setdefault("disks", {}); L["created"] = L.get("created") or now.isoformat()
    rates = refresh_prices(s, st, now)["rates"]
    mt_cache = {}; live = {}

    inst = s.get(f"{base}/aggregated/instances").json().get("items", {})
    for zkey, v in inst.items():
        for i in v.get("instances", []):
            iid = i["id"]; zone = i["zone"].rsplit("/", 1)[-1]; region = zone.rsplit("-", 1)[0]
            mtype = i["machineType"].rsplit("/", 1)[-1]; model = (i.get("scheduling") or {}).get("provisioningModel", "STANDARD")
            if i["status"] not in LIVE:
                continue
            size = _custom_size(mtype)
            if size is None:
                if (zone, mtype) not in mt_cache:
                    m = s.get(f"{base}/zones/{zone}/machineTypes/{mtype}").json()
                    mt_cache[(zone, mtype)] = (m.get("guestCpus", 0), m.get("memoryMb", 0) / 1024)
                size = mt_cache[(zone, mtype)]
            rate, how = machine_rate(rates, mtype, size[0], size[1], model, region)
            rec = L["instances"].setdefault(iid, {"name": i["name"], "zone": zone, "type": mtype, "model": model,
                                                  "usd": 0.0, "last": i.get("lastStartTimestamp") or i["creationTimestamp"]})
            rec["usd"] += rate * max(0.0, (now - _ts(rec["last"])).total_seconds()) / 3600
            rec.update(last=now.isoformat(), rate=rate, price=how, status=i["status"], ended=None)
            live[iid] = i
    for iid, rec in L["instances"].items():         # ended since the last tick: charged up to now once, then not
        if iid not in live and not rec.get("ended"):
            rec["usd"] += rec.get("rate", 0) * max(0.0, (now - _ts(rec["last"])).total_seconds()) / 3600
            rec.update(last=now.isoformat(), ended=now.isoformat())

    have = set()
    for zkey, v in s.get(f"{base}/aggregated/disks").json().get("items", {}).items():
        for d in v.get("disks", []):
            did = d["id"]; zone = d["zone"].rsplit("/", 1)[-1]; region = zone.rsplit("-", 1)[0]
            dtype = d["type"].rsplit("/", 1)[-1]; gb = float(d["sizeGb"])
            r = rates.get(f"DISK|{dtype}|{region}", FALLBACK_DISK)
            rec = L["disks"].setdefault(did, {"name": d["name"], "zone": zone, "type": dtype, "usd": 0.0,
                                              "last": d["creationTimestamp"]})
            rec["usd"] += gb * r / 730 * max(0.0, (now - _ts(rec["last"])).total_seconds()) / 3600
            rec.update(last=now.isoformat(), gb=gb, rate_gb_month=r, gone=False); have.add(did)
    for did, rec in L["disks"].items():
        if did not in have and not rec.get("gone"):
            rec["usd"] += rec.get("gb", 0) * rec.get("rate_gb_month", FALLBACK_DISK) / 730 * \
                max(0.0, (now - _ts(rec["last"])).total_seconds()) / 3600
            rec.update(last=now.isoformat(), gone=True)

    ledger = sum(r["usd"] for r in L["instances"].values()) + sum(r["usd"] for r in L["disks"].values())
    est = BASE + ledger * (1 + MARGIN) + MARGIN_USD
    stop_flag = st.get(STOP) is not None
    stop = stop_flag or est >= CAP
    acted = []
    if stop:
        for iid, i in live.items():
            zone = i["zone"].rsplit("/", 1)[-1]; acted.append(i["name"])
            if not DRY:
                s.delete(f"{base}/zones/{zone}/instances/{i['name']}")
        if not DRY and not stop_flag:
            st.put(STOP, json.dumps({"time": now.isoformat(), "estimate_usd": round(est, 2), "cap_usd": CAP,
                                     "why": "carhybrid cost guard: the estimated spend reached the cap; raise CAP_USD "
                                            "and delete this object to resume"}))
    L.update(updated=now.isoformat(), ledger_usd=round(ledger, 4), estimate_usd=round(est, 2), cap_usd=CAP,
             base_usd=BASE, stopped=stop, live=sorted(i["name"] for i in live.values()), deleted_now=acted, dry_run=DRY)
    if not DRY:
        st.put(LEDGER, json.dumps(L, indent=1))
    out = {k: L[k] for k in ("updated", "ledger_usd", "estimate_usd", "cap_usd", "stopped", "live", "deleted_now",
                             "dry_run")}
    print(json.dumps(out))
    return out


def entry(request=None):        # Cloud Run functions (gen2) HTTP entry point
    import google.auth
    from google.auth.transport.requests import AuthorizedSession
    cred, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    return json.dumps(tick(AuthorizedSession(cred)))


if __name__ == "__main__":      # by hand: PROJECT=.. BUCKET=.. DRY_RUN=1 python main.py (application-default login)
    print(entry())
