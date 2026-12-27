"""Prediction evidence must survive storage changes without changing its identity."""
import sqlite3

import pytest

from quant_news_monitor.models import iso_utc
from quant_news_monitor.research_ledger import ResearchLedger, canonical, digest
from test_research_ledger import ENGINE, POLICY, T0, quote, signal


KIND = "forecast_inputs"


@pytest.fixture
def ledger(tmp_path):
    return ResearchLedger(tmp_path / "research.db")


@pytest.fixture
def evidence():
    return {"market": quote(), "news": [
        {"title": f"黄金与比特币 {i}", "summary": "跨市场行情 🌐\n" * 32, "score": -0.25}
        for i in range(200)
    ]}


def forecast(ledger, context):
    return ledger.create_forecast(signal(), quote(), context, policy=POLICY, engine=ENGINE, now=T0)


def stored(ledger, identifier):
    with ledger.session() as db:
        return db.execute("SELECT payload FROM input_versions WHERE id=?", (identifier,)).fetchone()[0]


def insert_raw(ledger, version, body, checksum):
    with ledger.session() as db:
        return db.execute(
            "INSERT INTO input_versions(kind,identity,version,observed_at,payload,sha256) VALUES(?,?,?,?,?,?)",
            (KIND, "BTC", version, iso_utc(T0), body, checksum),
        ).lastrowid


def test_old_json_and_compressed_evidence_share_one_history(ledger, evidence):
    old = {**evidence, "revision": 1}
    old_id = insert_raw(ledger, 1, canonical(old), digest(old))
    assert ledger.observe(KIND, "BTC", old, now=T0)["id"] == old_id
    identifier = forecast(ledger, evidence)
    record = ledger.detail(identifier)
    assert record["inputs"] == evidence
    assert record["input_sha256"] == digest(evidence)
    packed = stored(ledger, record["input_id"])
    assert isinstance(packed, bytes)
    assert len(packed) < len(canonical(evidence).encode("utf-8"))
    repeated = ledger.observe(KIND, "BTC", evidence)
    assert repeated["id"] == record["input_id"]
    assert repeated["payload"] == canonical(evidence)
    assert repeated["version"] == 2
    assert [row["payload"] for row in ledger.inputs(KIND)["items"]] == [evidence, old]
    assert ledger.inputs("all")["items"][0]["payload"] == evidence
    assert ledger.latest_payloads(KIND) == [evidence]

    ledger.compact_rolling_cache()
    reopened = ResearchLedger(ledger.path)
    assert reopened.detail(identifier) == record
    assert reopened.input_detail(old_id)["payload"] == old
    assert reopened.input_detail(record["input_id"])["payload"] == evidence
    assert stored(reopened, record["input_id"]) == packed


def test_shared_fallback_decodes_only_public_forecasts(ledger, evidence, tmp_path):
    public = ledger.observe(KIND, "BTC", evidence)
    assert public["payload"] == canonical(evidence)
    private = ledger.observe("forecast_inputs:private", "BTC", evidence)
    assert stored(ledger, private["id"]) == canonical(evidence)
    local = ResearchLedger(tmp_path / "local.db", shared_path=ledger.path)
    assert local.inputs(KIND)["items"][0]["payload"] == evidence
    assert local.latest_payloads(KIND) == [evidence]
    assert local.inputs("forecast_inputs:private")["total"] == 0
    tiny = {"price": 50}
    saved = local.observe(KIND, "BTC", tiny)
    assert stored(local, saved["id"]) == canonical(tiny)
    assert local.latest_payloads(KIND) == [tiny]


def test_truncated_evidence_fails_explicitly(ledger, evidence):
    packed = stored(ledger, ledger.observe(KIND, "BTC", evidence)["id"])
    assert isinstance(packed, bytes)
    damaged = insert_raw(ledger, 2, packed[:-1], digest(evidence))
    with pytest.raises(ValueError):
        ledger.input_detail(damaged)


def test_valid_compressed_body_from_a_different_version_is_rejected(ledger, evidence):
    first = ledger.observe(KIND, "BTC", evidence)
    other = ledger.observe(KIND, "BTC", {**evidence, "revision": 2})
    swapped = insert_raw(ledger, 3, stored(ledger, other["id"]), first["sha256"])
    with pytest.raises(ValueError):
        ledger.input_detail(swapped)


def test_occupied_slot_does_not_save_changed_evidence(ledger, evidence):
    assert forecast(ledger, evidence)
    assert forecast(ledger, {"revision": 2}) is None
    assert ledger.inputs(KIND)["total"] == 1
    assert ledger.latest_payloads(KIND) == [evidence]


def test_forecast_insert_failure_rolls_back_input(ledger, evidence):
    with ledger.session() as db:
        db.execute("CREATE TRIGGER reject_forecast BEFORE INSERT ON forecasts "
                   "BEGIN SELECT RAISE(ABORT, 'fixture failure'); END")
    with pytest.raises(sqlite3.IntegrityError, match="fixture failure"):
        forecast(ledger, evidence)
    assert ledger.inputs(KIND)["total"] == 0
