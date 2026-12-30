import os
import tempfile
import unittest
from datetime import date, timedelta
from unittest.mock import patch

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"  # never the live database or your own

import ai_service


class DailyLimitTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"GEMINI_API_KEY": "test-key", "AI_DAILY_LIMIT": "2"})
        gemini = patch.object(ai_service, "_gemini", return_value="client")
        usage = patch.dict(ai_service._usage, {"day": None, "calls": 0})
        for patcher in (env, gemini, usage):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_stops_at_the_limit(self):
        ai_service._client()
        ai_service._client()
        with self.assertRaisesRegex(RuntimeError, "Daily AI limit"):
            ai_service._client()

    def test_new_day_starts_again(self):
        ai_service._usage.update(day=date.today() - timedelta(days=1), calls=2)
        self.assertEqual(ai_service._client(), "client")

    def test_call_that_would_go_over_is_refused(self):
        with self.assertRaises(RuntimeError):
            ai_service._client(calls=3)

    def test_limit_error_is_not_retried(self):
        self.assertFalse(ai_service._is_transient(RuntimeError("Daily AI limit reached")))


if __name__ == "__main__":
    unittest.main()
