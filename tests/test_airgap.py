import unittest

from conftest import make_env, socket_guard
from agecs.evidence.ingest import ingest_text
from agecs.ledger import verify_ledger
from agecs.mcax.bridge import Bridge
from agecs.orchestration.state_machine import run_query


class TestAirgap(unittest.TestCase):
    def test_full_pipeline_touches_no_socket(self):
        tmp, root, config, clock, conn, store = make_env()
        try:
            with socket_guard():
                ingest_text(store, "Pendulum period depends on gravity.",
                            source_id="note")
                answer = run_query(conn, clock, config,
                                   "pendulum period gravity")
                self.assertFalse(answer["abstained"])
                self.assertEqual(verify_ledger(conn), (True, None))
                # Bridge with no backend configured: queued, no socket.
                result = Bridge(conn, clock, config, store).push()
                self.assertEqual(result["synced"], 0)
                self.assertGreater(result["queued"], 0)
                self.assertIn("offline", result["status"])
        finally:
            conn.close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
