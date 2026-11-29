import unittest

from quant_news_monitor.dividend_announcements import parse_announcements


class DividendSourceIdentityTests(unittest.TestCase):
    def test_shanghai_provider_suffix_preserves_portfolio_identity(self):
        disclosure = dict(SECUCODE="600177.SH", SECURITY_CODE="600177",
                          PRETAX_BONUS_RMB=2, IMPL_PLAN_PROFILE="10派2.00元(含税)",
                          NOTICE_DATE="2026-09-12 00:00:00")
        rows = [disclosure, {**disclosure, "SECUCODE": "600177.SZ"},
                {**disclosure, "SECUCODE": "600178.SH"}]
        result = parse_announcements({"result": {"data": rows}}, "600177.SS")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["symbol"], "600177.SS")
        self.assertEqual(result[0]["per_share"], 0.2)
        self.assertEqual(result[0]["notice_date"], "2026-09-12")


if __name__ == "__main__":
    unittest.main()
