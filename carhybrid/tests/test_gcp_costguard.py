"""The GCP cost guard (carhybrid/cloud/gcp/costguard/main.py, DECISIONS Z28) against a fake Google API."""
import datetime as dt
import importlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cloud" / "gcp" / "costguard"))

T0 = dt.datetime(2026, 12, 5, 6, 0, tzinfo=dt.timezone.utc)
RATES = {"SPOT|N2|Core|northamerica-northeast2": 0.00248, "SPOT|N2|Ram|northamerica-northeast2": 0.000500,
         "STANDARD|N2|Core|northamerica-northeast2": 0.0349, "STANDARD|N2|Ram|northamerica-northeast2": 0.00468,
         "DISK|pd-balanced|northamerica-northeast2": 0.11}


class R:
    def __init__(self, code=200, body=None, text=None):
        self.status_code, self._b = code, body
        self.text = text if text is not None else json.dumps(body)

    def json(self):
        return self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class Fake:
    """compute (aggregated instances/disks, machineTypes, delete) and the bucket's objects."""

    def __init__(self):
        self.objects = {"costguard/prices.json": json.dumps({"fetched": T0.isoformat(), "rates": RATES})}
        self.instances, self.disks, self.deleted = [], [], []

    def add(self, name, mtype="n2-highmem-64", model="SPOT", start=T0, disk_gb=500):
        z = "northamerica-northeast2-a"
        self.instances.append({"id": name + "-id", "name": name, "zone": f".../zones/{z}", "status": "RUNNING",
                               "machineType": f".../machineTypes/{mtype}", "scheduling": {"provisioningModel": model},
                               "creationTimestamp": start.isoformat(), "lastStartTimestamp": start.isoformat()})
        self.disks.append({"id": name + "-disk", "name": name, "zone": f".../zones/{z}", "type": ".../pd-balanced",
                           "sizeGb": str(disk_gb), "creationTimestamp": start.isoformat()})

    def get(self, url, params=None):
        if "/o/" in url:
            name = url.rsplit("/o/", 1)[1].replace("%2F", "/")
            return R(200, text=self.objects[name]) if name in self.objects else R(404, text="")
        if url.endswith("/aggregated/instances"):
            return R(body={"items": {"zones/x": {"instances": self.instances}}})
        if url.endswith("/aggregated/disks"):
            return R(body={"items": {"zones/x": {"disks": self.disks}}})
        if "/machineTypes/" in url:
            return R(body={"guestCpus": 64, "memoryMb": 512 * 1024})
        raise AssertionError(url)

    def post(self, url, params=None, data=None, headers=None):
        self.objects[params["name"]] = data.decode(); return R(200, {})

    def delete(self, url):
        name = url.rsplit("/", 1)[1]; self.deleted.append(name)
        self.instances = [i for i in self.instances if i["name"] != name]
        self.disks = [d for d in self.disks if d["name"] != name]
        return R(200, {})


def guard(monkeypatch, **env):
    for k, v in {"PROJECT": "p", "BUCKET": "b", "CAP_USD": "200", "DRY_RUN": "0", **env}.items():
        monkeypatch.setenv(k, v)
    import main
    return importlib.reload(main)


def test_ledger_accrues_spot_machine_and_disk(monkeypatch):
    g = guard(monkeypatch); f = Fake(); f.add("ch-run")
    out = g.tick(f, T0 + dt.timedelta(hours=2))
    rate = 64 * 0.00248 + 512 * 0.0005                     # 0.4147 USD/h
    disk = 500 * 0.11 / 730                                 # USD/h
    assert out["ledger_usd"] == pytest.approx(2 * (rate + disk), rel=1e-3)
    assert out["estimate_usd"] == pytest.approx(2 * (rate + disk) * 1.1 + 2, rel=1e-3)
    assert not out["stopped"] and f.deleted == [] and "costguard/STOP" not in f.objects
    led = json.loads(f.objects["costguard/ledger.json"])
    assert led["instances"]["ch-run-id"]["price"] == "catalog"


def test_cap_deletes_everything_and_writes_stop(monkeypatch):
    g = guard(monkeypatch, CAP_USD="5"); f = Fake(); f.add("ch-a"); f.add("other", model="STANDARD")
    out = g.tick(f, T0 + dt.timedelta(hours=1))             # standard 64/512: ~4.6 USD/h -> estimate > 5
    assert out["stopped"] and sorted(f.deleted) == ["ch-a", "other"]
    assert json.loads(f.objects["costguard/STOP"])["cap_usd"] == 5.0
    f.add("ch-new", start=T0 + dt.timedelta(hours=1))      # a machine started after STOP is deleted too
    out = g.tick(f, T0 + dt.timedelta(hours=1, minutes=10))
    assert f.deleted[-1] == "ch-new" and out["stopped"]


def test_ended_machine_charged_once_then_stops_accruing(monkeypatch):
    g = guard(monkeypatch); f = Fake(); f.add("ch-a")
    g.tick(f, T0 + dt.timedelta(hours=1)); f.instances, f.disks = [], []
    a = g.tick(f, T0 + dt.timedelta(hours=1, minutes=10))["ledger_usd"]
    b = g.tick(f, T0 + dt.timedelta(hours=5))["ledger_usd"]
    assert a == b and a > 0


def test_unknown_family_uses_the_higher_fallback(monkeypatch):
    g = guard(monkeypatch); rate, how = g.machine_rate(RATES, "zz-weird-64", 64, 512, "SPOT", "northamerica-northeast2")
    assert how == "fallback" and rate > 64 * 0.0349 + 512 * 0.00468     # above the on-demand price


def test_dry_run_changes_nothing(monkeypatch):
    g = guard(monkeypatch, CAP_USD="1", DRY_RUN="1"); f = Fake(); f.add("ch-a")
    before = dict(f.objects); out = g.tick(f, T0 + dt.timedelta(hours=3))
    assert out["stopped"] and out["deleted_now"] == ["ch-a"] and f.deleted == [] and f.objects == before
