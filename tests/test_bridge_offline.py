import unittest

from conftest import make_env, socket_guard
from agecs.config import Config
from agecs.mcax.bridge import Bridge
from agecs.mcax.envelope import verify_envelope


class TestBridge(unittest.TestCase):
    def setUp(self):
        self.tmp, self.root, self.config, self.clock, self.conn, self.store = make_env()
        self.record = self.store.create_memory(
            content="Pendulum period depends on gravity.",
            epistemic_status="OBSERVED", provenance={"source_id": "lab-1"})

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_offline_queue_no_socket(self):
        with socket_guard():
            result = Bridge(self.conn, self.clock, self.config,
                            self.store).push()
        self.assertEqual(result["synced"], 0)
        self.assertEqual(result["queued"], 1)
        self.assertIn("offline", result["status"])

    def test_push_payload_shape_with_fake_transport(self):
        captured = {}

        def transport(url, payload, headers):
            captured["url"] = url
            captured["payload"] = payload
            captured["headers"] = headers
            return 201, {"ok": True}

        config = Config(root=self.root, deterministic=True,
                        backend_url="https://backend.example",
                        backend_api_key="test-key-123456")
        result = Bridge(self.conn, self.clock, config, self.store,
                        transport=transport).push()
        self.assertEqual(result["synced"], 1)
        self.assertEqual(result["queued"], 0)
        self.assertTrue(captured["url"].endswith("/api/v1/memory/records"))
        self.assertEqual(captured["headers"]["X-API-Key"], "test-key-123456")
        payload = captured["payload"]
        for field in ("record_id", "domain_id", "record_type", "content",
                      "entity_ids", "epistemic_status", "confidence",
                      "provenance", "attributes", "relationships",
                      "dimensions", "schema_version", "acl", "layer",
                      "importance", "valid_from", "valid_until", "archived",
                      "superseded_by", "created_at", "embeddings"):
            self.assertIn(field, payload)
        self.assertEqual(len(payload["embeddings"]), 2)
        for embedding in payload["embeddings"]:
            self.assertEqual(
                verify_envelope(embedding["metadata_envelope"]), [])
            self.assertEqual(embedding["metadata_hash"],
                             embedding["metadata_envelope"]["metadata_hash"])
            self.assertEqual(len(embedding["vector"]), 64)
        # Ledger recorded push + ack.
        types = [r[0] for r in self.conn.execute(
            "SELECT entry_type FROM provenance_ledger"
            " WHERE entry_type LIKE 'sync.%' ORDER BY seq ASC")]
        self.assertEqual(types, ["sync.push", "sync.ack"])

    def test_failure_retains_queue(self):
        def transport(url, payload, headers):
            raise ConnectionError("backend unreachable")

        config = Config(root=self.root, deterministic=True,
                        backend_url="https://backend.example")
        result = Bridge(self.conn, self.clock, config, self.store,
                        transport=transport).push()
        self.assertEqual(result["synced"], 0)
        self.assertEqual(result["queued"], 1)
        self.assertTrue(result["errors"])


if __name__ == "__main__":
    unittest.main()
