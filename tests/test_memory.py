import unittest

from conftest import make_env
from agecs.mcax.domains import SEED_DOMAINS
from agecs.memory.entities import normalize_name, resolve_alias
from agecs.validator import ValidationError


class TestMemory(unittest.TestCase):
    def setUp(self):
        self.tmp, self.root, self.config, self.clock, self.conn, self.store = make_env()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_domain_seeding_is_14(self):
        count = self.conn.execute("SELECT COUNT(*) FROM domains").fetchone()[0]
        self.assertEqual(count, 14)
        self.assertEqual(len(SEED_DOMAINS), 14)

    def test_create_get_and_content_addressed_dedupe(self):
        kw = dict(content="The pendulum period depends on gravity.",
                  epistemic_status="OBSERVED",
                  provenance={"source_id": "note-1"})
        first = self.store.create_memory(**kw)
        second = self.store.create_memory(**kw)
        self.assertEqual(first["record_id"], second["record_id"])
        self.assertTrue(first["record_id"].startswith("rec_"))
        self.assertEqual(first["domain_id"], "physics")
        self.assertIsNone(first["confidence"])  # null until calibrated
        count = self.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        self.assertEqual(count, 1)

    def test_verified_requires_source(self):
        with self.assertRaises(ValidationError):
            self.store.create_memory(content="unsourced claim",
                                     epistemic_status="VERIFIED")

    def test_entity_normalization_and_alias(self):
        self.assertEqual(normalize_name("  Roosevelt Island "),
                         "roosevelt island")
        record = self.store.create_memory(
            content="Roosevelt Island sits in the East River channel.",
            epistemic_status="OBSERVED", provenance={"source_id": "geo"})
        self.assertTrue(record["entity_ids"])
        self.assertIn(resolve_alias(self.conn, "ROOSEVELT ISLAND"),
                      record["entity_ids"])

    def test_update_reembeds_and_bumps_version(self):
        record = self.store.create_memory(
            content="alpha beta gamma", epistemic_status="OBSERVED",
            provenance={"source_id": "s"})
        updated = self.store.update_memory(
            record["record_id"], content="alpha beta delta epsilon")
        self.assertEqual(updated["version"], record["version"] + 1)
        rows = self.store.embedding_rows(record["record_id"])
        self.assertEqual(len(rows), 2)
        from agecs.mcax.envelope import verify_envelope
        for row in rows:
            self.assertEqual(verify_envelope(row["metadata_envelope"]), [])

    def test_batch_create_one_transaction(self):
        items = [{"content": f"batch record {i} pendulum gravity",
                  "epistemic_status": "OBSERVED",
                  "provenance": {"source_id": f"b{i}"}} for i in range(50)]
        records = self.store.batch_create(items)
        self.assertEqual(len(records), 50)
        count = self.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        self.assertEqual(count, 50)
        from agecs.ledger import verify_ledger
        self.assertEqual(verify_ledger(self.conn), (True, None))


if __name__ == "__main__":
    unittest.main()
