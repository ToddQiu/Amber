"""Shared market-data layer: classification, fallback, migration guards."""
import sqlite3
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from quant_news_monitor.research_ledger import ResearchLedger
from quant_news_monitor.shared_layer import (
    SharedResearchReader, is_private_input_kind, is_shared_input_kind)


def _ledger(tmp_path, name="research.db", **kw):
    return ResearchLedger(tmp_path / name, **kw)


def test_classification_allowlist_only():
    assert is_shared_input_kind("news")
    assert is_shared_input_kind("etf_holdings")
    assert is_shared_input_kind("forecast_inputs")
    for kind in ("investment_plan", "investment_plan:p1", "research_card",
                 "valuation_model", "portfolio_research",
                 "portfolio_research:p1", "unknown_kind", ""):
        assert not is_shared_input_kind(kind), kind
    assert is_private_input_kind("investment_plan:p1")
    assert is_private_input_kind("portfolio_analysis_inputs")


def test_default_no_shared_behaviour_unchanged(tmp_path):
    ledger = _ledger(tmp_path)
    ledger.observe("news", "US:AAA:http://x", {"title": "t"})
    assert ledger.inputs("news")["total"] == 1
    assert ledger.inputs("etf_holdings")["total"] == 0
    assert ledger.latest_payloads("etf_holdings") == []


def test_shared_fallback_only_when_local_empty(tmp_path):
    shared = _ledger(tmp_path, "shared.db")
    shared.observe("etf_holdings", "SPY", {"holdings": [1, 2]})
    shared.observe("investment_plan", "secret", {"plan": True})
    local = _ledger(tmp_path, "local.db",
                    shared_path=tmp_path / "shared.db")
    got = local.inputs("etf_holdings")
    assert got["total"] == 1
    assert got["items"][0]["payload"] == {"holdings": [1, 2]}
    assert got["items"][0]["source"] == "shared"
    assert local.latest_payloads("etf_holdings") == [{"holdings": [1, 2]}]
    # Private kinds never come from the shared file.
    assert local.inputs("investment_plan")["total"] == 0
    # Local rows win: fallback does not merge or override.
    local.observe("etf_holdings", "QQQ", {"holdings": [3]})
    got = local.inputs("etf_holdings")
    assert got["total"] == 1
    assert got["items"][0]["payload"] == {"holdings": [3]}


def test_reader_missing_file_is_empty(tmp_path):
    reader = SharedResearchReader(tmp_path / "nope.db")
    assert reader.inputs("news") == {"items": [], "total": 0}
    assert reader.latest_payloads("news") == []
    assert reader.inputs("research_card") == {"items": [], "total": 0}


def test_migration_script_dry_run_and_guards(tmp_path):
    src = _ledger(tmp_path, "src.db")
    src.observe("news", "n1", {"title": "t"})
    src.observe("investment_plan", "secret", {"plan": True})
    script = (Path(__file__).resolve().parent.parent
              / "scripts" / "migrate_shared_layer.py")
    shared = tmp_path / "shared" / "research.db"
    out = subprocess.run(
        [sys.executable, str(script), "--source", str(tmp_path / "src.db"),
         "--shared", str(shared)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "dry-run" in out.stdout
    assert not shared.exists()
    # --apply without confirmation/backup is refused.
    out = subprocess.run(
        [sys.executable, str(script), "--source", str(tmp_path / "src.db"),
         "--shared", str(shared), "--apply"],
        capture_output=True, text=True)
    assert out.returncode == 2
    assert not shared.exists()
    # Confirmed apply copies only shared kinds, source untouched.
    out = subprocess.run(
        [sys.executable, str(script), "--source", str(tmp_path / "src.db"),
         "--shared", str(shared), "--apply", "--confirm-shared-layer",
         "--backup-dir", str(tmp_path / "backup")],
        capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    db = sqlite3.connect(shared)
    kinds = [r[0] for r in db.execute(
        "SELECT DISTINCT kind FROM input_versions")]
    assert kinds == ["news"]
    assert list((tmp_path / "backup").glob("*.db"))
