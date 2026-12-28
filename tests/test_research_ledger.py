import json
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor.analyzers import RuleAnalyzer
from quant_news_monitor.asset_monitor import _parse_iso_datetime
from quant_news_monitor.forward_monitor import ForwardMonitor
from quant_news_monitor.models import NewsItem, iso_utc, utc_now
from quant_news_monitor.research_ledger import ResearchLedger, RecordingAnalyzer, digest, news_payload, paper_return
from quant_news_monitor.storage import NewsStore


T0 = datetime(2026,9,8,1,0,tzinfo=timezone.utc)
POLICY = {"fee_bps":5.,"slippage_bps":2.,"latency_seconds":1}
ENGINE = {"version":"test","code_sha256":"test-engine"}


def quote(now=T0, price=100., asset="BTC", source="fixture"):
    return {"key":asset,"symbol":"BTC-USD" if asset=="BTC" else "XAU-USD","price":price,
            "price_time":iso_utc(now),"source":source,"currency":"USD","delayed":False}


def signal(now=T0, probability=70., asset="BTC", horizon="15m"):
    return {"asset":asset,"horizon":horizon,"up_probability":probability,"updated_at":iso_utc(now)}


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.ledger = ResearchLedger(self.root/"research.db")

    def tearDown(self):
        self.temp.cleanup()

    def forecast(self, *, now=T0, probability=70, policy=None, engine=None):
        return self.ledger.create_forecast(signal(now,probability),quote(now),{"text":"original evidence"},
                                           policy=policy or POLICY,engine=engine or ENGINE,now=now)

    def enter(self, now=T0+timedelta(seconds=2), price=101):
        self.ledger.advance([quote(now,price)],now=now)

    def settle(self, now=T0+timedelta(minutes=15), price=102):
        self.ledger.advance([quote(now,price)],now=now)

    def test_input_versions_freeze_publication_receipt_and_metrics(self):
        first=self.ledger.observe("social","x:1",{"text":"$MU bullish","likes":3},published_at=iso_utc(T0-timedelta(hours=1)),now=T0)
        repeated=self.ledger.observe("social","x:1",{"text":"$MU bullish","likes":3},now=T0+timedelta(minutes=5))
        updated=self.ledger.observe("social","x:1",{"text":"$MU bearish","likes":100000},published_at=iso_utc(T0-timedelta(hours=1)),now=T0+timedelta(hours=10))
        self.assertEqual(first["id"],repeated["id"])
        self.assertEqual(updated["version"],2)
        detail=self.ledger.input_detail(first["id"])
        self.assertEqual(detail["payload"]["likes"],3)
        self.assertEqual(detail["observed_at"],iso_utc(T0))
        self.assertEqual(detail["published_at"],iso_utc(T0-timedelta(hours=1)))
        self.assertEqual(len(detail["versions"]),2)

    def test_reversion_to_old_content_is_a_new_version(self):
        for number in (1,2,1): last=self.ledger.observe("news","id",{"n":number})
        self.assertEqual(last["version"],3)

    def test_observation_serializes_once_without_changing_evidence_hash(self):
        from quant_news_monitor.research_ledger import canonical
        payload = {"text": "Original evidence", "value": None, "weight": -1.25}
        with patch("quant_news_monitor.research_ledger.canonical", wraps=canonical) as encode:
            saved = self.ledger.observe("news", "once", payload)
        encode.assert_called_once_with(payload)
        self.assertEqual(saved["sha256"], digest(payload))
        self.assertEqual(json.loads(saved["payload"]), payload)

    def test_news_identity_retains_article_id_but_ignores_tracking_parameters(self):
        def identity(url):
            return news_payload(NewsItem("US","MU","Title","Text","source",url,T0))[0]
        self.assertNotEqual(identity("https://example.com/article?id=1"),identity("https://example.com/article?id=2"))
        self.assertEqual(identity("https://example.com/article?id=1&utm_source=rss#story"),identity("https://example.com/article?id=1"))

    def test_tables_reject_updates_and_deletes(self):
        identifier=self.forecast(); self.enter(); self.settle()
        version=self.ledger.observe("news","test",{"text":"abc"},now=T0)
        self.ledger.record_analysis(version["id"],"BTC",{},started_at=T0,completed_at=T0,engine="test",metadata={})
        for table in ("input_versions","analysis_records","forecasts","forecast_entries","forecast_outcomes"):
            with self.subTest(table=table),self.assertRaises(sqlite3.IntegrityError),self.ledger.session() as db:
                db.execute(f"DELETE FROM {table}")
        with self.assertRaises(sqlite3.IntegrityError),self.ledger.session() as db:
            db.execute("UPDATE forecasts SET due_at=? WHERE id=?",(iso_utc(T0),identifier))

    def test_analysis_cannot_precede_known_input(self):
        version=self.ledger.observe("news","test",{},now=T0)
        with self.assertRaises(ValueError):
            self.ledger.record_analysis(version["id"],"BTC",{},started_at=T0-timedelta(seconds=1),completed_at=T0,engine="test",metadata={})

    def test_old_future_delayed_or_undated_quote_cannot_start_forecast(self):
        for bad in ({**quote(),"price_time":iso_utc(T0-timedelta(seconds=121))},
                    {**quote(),"price_time":iso_utc(T0+timedelta(seconds=1))}, {**quote(),"price_time":""},
                    {**quote(),"delayed":True}, {**quote(),"price":float("nan")}, {**quote(),"currency":"USDT"}):
            with self.subTest(bad=bad):
                self.assertIsNone(self.ledger.create_forecast(signal(),bad,{},policy=POLICY,engine=ENGINE,now=T0))

    def test_old_model_signal_is_not_backfilled(self):
        now=T0+timedelta(minutes=2)
        self.assertIsNone(self.ledger.create_forecast(signal(),quote(now),{},policy=POLICY,engine=ENGINE,now=now))

    def test_input_and_decision_are_frozen_deep_copies(self):
        inputs={"news":[{"text":"original","likes":1}]}; q=quote(); row=signal()
        identifier=self.ledger.create_forecast(row,q,inputs,policy=POLICY,engine=ENGINE,now=T0)
        inputs["news"][0]["likes"]=999; q["price"]=999; row["up_probability"]=10
        detail=self.ledger.detail(identifier)
        self.assertEqual(detail["inputs"]["news"][0]["likes"],1)
        self.assertEqual(detail["reference_quote"]["price"],100)
        self.assertEqual(detail["up_probability"],.7)
        self.assertEqual(digest(detail["inputs"]),detail["input_sha256"])

    def test_entry_requires_new_quote_after_latency_and_same_source(self):
        identifier=self.forecast()
        for q in (quote(),quote(T0+timedelta(seconds=2),source="different"),quote(T0+timedelta(seconds=4))):
            self.ledger.advance([q],now=T0+timedelta(seconds=3))
            self.assertIsNone(self.ledger.detail(identifier)["entry"])
        self.enter()
        detail=self.ledger.detail(identifier)
        self.assertEqual(detail["entry"]["quote"]["price"],101)
        self.assertEqual(detail["entry"]["actual_delay_seconds"],2)

    def test_forecast_accuracy_and_trade_return_use_different_reference_prices(self):
        identifier=self.forecast(); self.enter(price=101)
        self.settle(price=100.5)
        outcome=self.ledger.detail(identifier)["outcome"]
        self.assertTrue(outcome["hit"])
        self.assertAlmostEqual(outcome["actual_return_pct"],.5)
        self.assertLess(outcome["gross_return_pct"],0)
        self.assertLess(outcome["net_return_pct"],outcome["gross_return_pct"])
        self.assertAlmostEqual(outcome["brier"],.09)

    def test_exit_must_be_at_or_after_due_not_a_stale_last_price(self):
        identifier=self.forecast(); self.enter()
        due=T0+timedelta(minutes=15)
        self.ledger.advance([quote(due-timedelta(seconds=1),110)],now=due)
        self.assertIsNone(self.ledger.detail(identifier)["outcome"])
        self.settle(now=due+timedelta(seconds=1))
        self.assertEqual(self.ledger.detail(identifier)["status"],"evaluated")

    def test_result_is_never_overwritten_after_restart_or_new_price(self):
        identifier=self.forecast(); self.enter(); self.settle()
        original=self.ledger.detail(identifier)
        restarted=ResearchLedger(self.ledger.path)
        restarted.advance([quote(T0+timedelta(minutes=16),999)],now=T0+timedelta(minutes=16))
        self.assertEqual(restarted.detail(identifier),original)

    def test_missing_entry_is_recorded_not_assumed_at_reference_price(self):
        identifier=self.forecast()
        self.enter(now=T0+timedelta(seconds=122))
        result=self.ledger.detail(identifier)
        self.assertEqual(result["status"],"missed_entry")
        self.assertNotIn("net_return_pct",result["outcome"])
        stats=self.ledger.statistics()
        self.assertEqual(stats["summary"]["missing"],1)
        self.assertIsNone(stats["groups"][0]["hit_rate"])
        self.assertIsNone(self.forecast(now=T0+timedelta(minutes=3)))

    def test_late_received_historical_exit_does_not_repair_a_gap(self):
        identifier=self.forecast(); self.enter()
        due=T0+timedelta(minutes=15)
        self.ledger.advance([quote(due,102)],now=due+timedelta(seconds=181))
        self.assertEqual(self.ledger.detail(identifier)["status"],"missed_exit")

    def test_same_asset_horizon_cannot_overlap_even_with_new_protocol(self):
        self.forecast()
        self.assertIsNone(self.forecast(now=T0+timedelta(seconds=1),policy={**POLICY,"fee_bps":9}))
        self.assertEqual(len(self.ledger.active_slots()),1)

    def test_protocols_and_engines_are_separate_statistical_cohorts(self):
        self.forecast(); self.enter(); self.settle()
        now=T0+timedelta(minutes=16)
        self.forecast(now=now,policy={**POLICY,"fee_bps":9},engine={**ENGINE,"version":"v2"})
        groups=self.ledger.statistics()["groups"]
        self.assertEqual(len(groups),2)
        self.assertNotEqual(groups[0]["cohort"],groups[1]["cohort"])
        self.assertEqual(groups[0]["policy"]["fee_bps"],5)

    def test_neutral_predictions_have_no_fictional_trades_or_fees(self):
        identifier=self.forecast(probability=50); self.enter(); self.settle()
        result=self.ledger.detail(identifier)
        self.assertEqual(result["outcome"]["net_return_pct"],0)
        self.assertIsNone(result["outcome"]["hit"])
        stats=self.ledger.statistics()["groups"][0]
        self.assertIsNone(stats["hit_rate"])
        self.assertEqual(stats["brier"],.25)
        self.assertEqual(stats["bins"][5]["count"],1)

    def test_short_and_long_simulations_include_both_sides_of_costs(self):
        for side,exit_price in ((1,110),(-1,90)):
            result=paper_return(side,100,exit_price,POLICY)
            self.assertAlmostEqual(result["gross_return_pct"],10)
            self.assertLess(result["net_return_pct"],10)
            self.assertGreater(result["cost_pct"],.1)

    def test_filters_pagination_and_missing_detail(self):
        identifier=self.forecast(); self.enter(); self.settle()
        rows,total=self.ledger.forecasts(asset="GOLD")
        self.assertEqual((rows,total),([],0))
        self.assertEqual(self.ledger.forecasts(status="evaluated")[1],1)
        self.assertEqual(self.ledger.forecasts(offset=1)[0],[])
        with self.assertRaises(ValueError): self.ledger.detail("unknown")

    def test_recording_analyzer_keeps_exact_input_output_and_failure(self):
        item=NewsItem("US","MU","Micron earnings beat","raw text","test","https://example.com/news",utc_now())
        analyzer=RecordingAnalyzer(RuleAnalyzer(),self.ledger)
        analysis=analyzer.analyze(item)
        version=self.ledger.inputs("news")["items"][0]
        detail=self.ledger.input_detail(version["id"])
        record=detail["analyses"][0]
        self.assertEqual(detail["payload"]["summary"],"raw text")
        self.assertEqual(record["output"]["score"],analysis.score)
        self.assertGreaterEqual(record["metadata"]["latency_seconds"],0)
        with patch.object(analyzer.analyzer,"analyze",side_effect=RuntimeError("failed")),self.assertRaises(RuntimeError): analyzer.analyze(item)
        self.assertEqual(self.ledger.input_detail(version["id"])["analyses"][1]["output"]["status"],"failed")

    def test_news_summary_revision_is_reanalyzed_without_losing_history(self):
        store=NewsStore(self.root/"news.db")
        first=NewsItem("US","MU","Micron results","first","test","https://example.com/news",utc_now())
        second=NewsItem("US","MU",first.title,"corrected",first.source,first.url,first.published_at)
        analyzer=RecordingAnalyzer(RuleAnalyzer(),self.ledger)
        store.add_items([first]);store.save_analysis(first,analyzer.analyze(first),utc_now())
        store.add_items([second])
        self.assertEqual(store.pending_items()[0].summary,"corrected")
        analyzer.analyze(second)
        self.assertEqual(self.ledger.inputs("news")["total"],2)

    def test_invalid_quote_time_is_not_substituted_with_now(self):
        for value in ("bad","","2026-09-08T12:00:00"):
            with self.subTest(value=value),self.assertRaises(ValueError): _parse_iso_datetime(value,strict=True)


class ForwardMonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();root=Path(self.temp.name)
        self.path=root/"config.json";self.path.write_text(json.dumps({"watchlist":[{"market":"US","symbol":"MU","name":"Micron","query":"Micron"}]}),encoding="utf-8")
        self.ledger=ResearchLedger(root/"research.db")
        self.now=T0
        self.market=quote();self.signal=signal()
        self.monitor=ForwardMonitor(self.path,self.ledger,self.snapshot,now=lambda:self.now)

    def tearDown(self): self.monitor.shutdown();self.temp.cleanup()

    def snapshot(self):
        return {"assets":[self.market],"probabilities":[self.signal],
                "research_inputs":{"markets":{"BTC":self.market},"bars":{"BTC":[[1,100,100,100,100,0]]},"news":[],"base_signals":[self.signal]}}

    def test_background_sampler_uses_same_snapshot_and_never_overlaps(self):
        self.monitor.step();self.monitor.step()
        records,total=self.ledger.forecasts()
        self.assertEqual(total,1)
        self.assertEqual(self.ledger.detail(records[0]["id"])["inputs"]["market"]["price"],100)

    def test_pause_stops_new_records_but_existing_records_finish(self):
        self.monitor.step();self.monitor.configure({"enabled":False})
        self.now=T0+timedelta(seconds=2);self.market=quote(self.now,101);self.monitor.step()
        self.now=T0+timedelta(minutes=15);self.market=quote(self.now,102);self.signal=signal(self.now);self.monitor.step()
        self.assertEqual(self.ledger.forecasts()[1],1)
        self.assertEqual(self.ledger.forecasts()[0][0]["status"],"evaluated")

    def test_settings_validation_and_no_synthetic_startup(self):
        for payload in (None,[],{"enabled":"true"},{"latency_seconds":0},{"latency_seconds":None},{"costs":{"BTC":{"fee_bps":float("nan")}}}):
            with self.subTest(payload=payload),self.assertRaises(ValueError): self.monitor.configure(payload)
        self.monitor.snapshot_provider=lambda:{}
        self.monitor.step()
        self.assertEqual(self.ledger.forecasts()[1],0)

    def test_compact_rolling_cache_losslessly_compresses_legacy_text_forecast_inputs(self):
        from contextlib import closing
        import hashlib
        import sqlite3
        from unittest.mock import patch
        big_context = {"news": [{"title": f"Headline {i}", "summary": "x" * 200} for i in range(40)]}
        # Simulate a legacy pre-1.3.1 database storing raw uncompressed TEXT in input_versions.
        with patch("quant_news_monitor.research_ledger.encode_input",
                   side_effect=lambda kind, text: (text, hashlib.sha256(text.encode("utf-8")).hexdigest())):
            fid = self.ledger.create_forecast(self.signal, self.market, big_context, policy=POLICY, engine=ENGINE, now=T0)
        self.assertIsNotNone(fid)
        before_detail = self.ledger.detail(fid)
        with closing(sqlite3.connect(self.ledger.path)) as db:
            stored_before = db.execute("SELECT typeof(payload) FROM input_versions WHERE kind='forecast_inputs'").fetchone()[0]
        self.assertEqual(stored_before, "text")
        stats = self.ledger.compact_rolling_cache()
        self.assertTrue(stats["integrity_ok"])
        with closing(sqlite3.connect(self.ledger.path)) as db:
            stored_after = db.execute("SELECT typeof(payload) FROM input_versions WHERE kind='forecast_inputs'").fetchone()[0]
        self.assertEqual(stored_after, "blob")
        self.assertEqual(self.ledger.detail(fid)["inputs"], before_detail["inputs"])


if __name__ == "__main__": unittest.main()
