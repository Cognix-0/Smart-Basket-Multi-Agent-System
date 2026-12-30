import os
import tempfile
import unittest

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"  # never the live database or your own

from fastapi.testclient import TestClient

from main import app

client = TestClient(app)
AMMA = {"X-Owner-Token": "amma-browser-token-1"}
STRANGER = {"X-Owner-Token": "stranger-browser-token-1"}


class PrivacyTests(unittest.TestCase):
    def test_stranger_cannot_see_family_agent_runs(self):
        chat = client.post("/api/chat", json={"message": "hello"}, headers=AMMA)
        self.assertEqual(chat.status_code, 200)

        mine = client.get("/api/agent-runs", headers=AMMA).json()
        self.assertTrue(mine)
        theirs = client.get("/api/agent-runs", headers=STRANGER).json()
        self.assertFalse({r["session_id"] for r in mine} & {r["session_id"] for r in theirs})

    def test_agent_runs_need_a_token(self):
        self.assertEqual(client.get("/api/agent-runs").status_code, 401)


if __name__ == "__main__":
    unittest.main()
