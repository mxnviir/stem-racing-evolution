"""carhybrid cost guard (owner 2026-11-30: "anything above 120 just stops everything").

A Lambda run every 10 minutes (carhybrid/aws/costguard/setup.sh). AWS's own billing data (Cost Explorer, Budgets) lags by
up to a day, so this keeps its own ledger instead: every instance tagged carhybrid-run in REGIONS accrues
(time it was seen running) x (the live spot price of its type and zone; on-demand instances: ONDEMAND_RATE), and every
volume it has seen on them accrues GB x EBS_RATE x time, kept or not, until the volume is gone. The ledger is in
s3://LEDGER_BUCKET/costguard/ledger.json. Estimate = BASE_USD + ledger x (1 + MARGIN) + MARGIN_USD.

When the estimate reaches CAP_USD: each carhybrid instance's volumes are set to survive termination (the data stays),
the instances are terminated (a one-time spot instance cannot be stopped; termination is the only way to end its
charges), and s3://LEDGER_BUCKET/costguard/STOP is written, which launch.sh refuses to launch past. While STOP exists
every new carhybrid instance is terminated the same way. To resume: raise CAP_USD and delete STOP.
DRY_RUN=1 reports what it would do and changes nothing.
"""
from __future__ import annotations

import datetime as dt
import json
import os

import boto3

REGIONS = [r for r in os.environ.get("REGIONS", "us-east-1,ap-south-1").split(",") if r]
CAP = float(os.environ.get("CAP_USD", "120"))
BASE = float(os.environ.get("BASE_USD", "0"))
MARGIN = float(os.environ.get("MARGIN", "0.10"))
MARGIN_USD = float(os.environ.get("MARGIN_USD", "2"))
EBS_RATE = float(os.environ.get("EBS_USD_PER_GB_MONTH", "0.0912"))     # the higher of us-east-1 (0.08) and Mumbai
ONDEMAND = json.loads(os.environ.get("ONDEMAND_RATE", '{"r6a.16xlarge": 3.63}'))
BUCKET = os.environ["LEDGER_BUCKET"]
DRY = os.environ.get("DRY_RUN", "0") == "1"
KEY, STOP = "costguard/ledger.json", "costguard/STOP"
s3 = boto3.client("s3")


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _load():
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key=KEY)["Body"].read())
    except s3.exceptions.NoSuchKey:
        return {"instances": {}, "volumes": {}, "created": _now().isoformat()}


def _spot_price(ec2, itype, az, cache):
    k = (itype, az)
    if k not in cache:
        h = ec2.describe_spot_price_history(InstanceTypes=[itype], AvailabilityZone=az,
                                            ProductDescriptions=["Linux/UNIX"],
                                            StartTime=_now() - dt.timedelta(hours=3))["SpotPriceHistory"]
        cache[k] = max([float(p["SpotPrice"]) for p in h] or [ONDEMAND.get(itype, 5.0)])
    return cache[k]


def _stop_set():
    try:
        s3.head_object(Bucket=BUCKET, Key=STOP)
        return True
    except Exception:
        return False


def handler(event=None, context=None):
    now = _now(); L = _load(); seen_vol = set(); live = {}
    for region in REGIONS:
        ec2 = boto3.client("ec2", region_name=region); cache = {}
        pages = ec2.get_paginator("describe_instances").paginate(
            Filters=[{"Name": "tag-key", "Values": ["carhybrid-run"]},
                     {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "shutting-down"]}])
        for page in pages:
            for r in page["Reservations"]:
                for i in r["Instances"]:
                    iid = i["InstanceId"]; it = i["InstanceType"]; az = i["Placement"]["AvailabilityZone"]
                    rate = (_spot_price(ec2, it, az, cache) if i.get("InstanceLifecycle") == "spot"
                            else ONDEMAND.get(it, 5.0))
                    rec = L["instances"].setdefault(iid, {"region": region, "type": it, "az": az, "usd": 0.0,
                                                          "last": i["LaunchTime"].isoformat()})
                    last = dt.datetime.fromisoformat(rec["last"])
                    rec["usd"] += rate * max(0.0, (now - last).total_seconds()) / 3600
                    rec.update(last=now.isoformat(), rate=rate, state=i["State"]["Name"], ended=None)
                    live[iid] = (region, i)
                    for b in i.get("BlockDeviceMappings", []):
                        if "Ebs" in b:
                            L["volumes"].setdefault(b["Ebs"]["VolumeId"], {"region": region, "usd": 0.0,
                                                                         "last": i["LaunchTime"].isoformat()})
        # instances that ended since the last run: charge them up to now once, then stop accruing
        for iid, rec in L["instances"].items():
            if rec["region"] == region and iid not in live and not rec.get("ended"):
                last = dt.datetime.fromisoformat(rec["last"])
                rec["usd"] += rec.get("rate", 0) * max(0.0, (now - last).total_seconds()) / 3600
                rec.update(last=now.isoformat(), ended=now.isoformat())
        # volumes: accrue while they exist (kept disks keep costing)
        vids = [v for v, rec in L["volumes"].items() if rec["region"] == region and not rec.get("gone")]
        if vids:
            have = {}
            for v in vids:
                try:
                    d = ec2.describe_volumes(VolumeIds=[v])["Volumes"][0]; have[v] = d["Size"]
                except Exception:
                    pass
            for v in vids:
                rec = L["volumes"][v]; last = dt.datetime.fromisoformat(rec["last"])
                gb = have.get(v, rec.get("gb", 0))
                rec["usd"] += gb * EBS_RATE / 730 * max(0.0, (now - last).total_seconds()) / 3600
                rec.update(last=now.isoformat(), gb=gb, gone=v not in have)
                seen_vol.add(v)
    ledger = sum(r["usd"] for r in L["instances"].values()) + sum(r["usd"] for r in L["volumes"].values())
    est = BASE + ledger * (1 + MARGIN) + MARGIN_USD
    stop = _stop_set() or est >= CAP
    acted = []
    if stop:
        for iid, (region, i) in live.items():
            ec2 = boto3.client("ec2", region_name=region)
            acted.append(iid)
            if DRY:
                continue
            for b in i.get("BlockDeviceMappings", []):          # keep the data: the disk survives the termination
                if "Ebs" in b:
                    try:
                        ec2.modify_instance_attribute(InstanceId=iid, BlockDeviceMappings=[
                            {"DeviceName": b["DeviceName"], "Ebs": {"DeleteOnTermination": False}}])
                    except Exception as e:
                        print(f"keep disk {iid} {b['DeviceName']}: {e!r}")
            ec2.terminate_instances(InstanceIds=[iid])
        if not DRY and not _stop_set():
            s3.put_object(Bucket=BUCKET, Key=STOP, Body=json.dumps(
                {"time": now.isoformat(), "estimate_usd": round(est, 2), "cap_usd": CAP,
                 "why": "carhybrid cost guard: the estimated spend reached the cap; delete this object and raise "
                        "CAP_USD to resume"}).encode())
    L.update(updated=now.isoformat(), ledger_usd=round(ledger, 4), estimate_usd=round(est, 2), cap_usd=CAP,
             stopped=stop, live=sorted(live), terminated_now=acted, dry_run=DRY)
    if not DRY:
        s3.put_object(Bucket=BUCKET, Key=KEY, Body=json.dumps(L, indent=1).encode())
    out = {k: L[k] for k in ("updated", "ledger_usd", "estimate_usd", "cap_usd", "stopped", "live", "terminated_now",
                             "dry_run")}
    print(json.dumps(out))
    return out
