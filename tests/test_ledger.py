import sqlite3
import unittest

from conftest import make_env
from agecs.ledger import verify_incremental, verify_ledger


class TestLedger(unittest.TestCase):
    def setUp(self):
        self.tmp, self.root, self.config, self.clock, self.conn, self.store = make_env()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_clean_chain_verifies(self):
        self.store.create_memory(content="pendulum period gravity",
                                 epistemic_status="OBSERVED",
                                 provenance={"source_id": "s1"})
        self.assertEqual(verify_ledger(self.conn), (True, None))

    def test_tamper_blocked_by_trigger(self):
        self.store.create_memory(content="pendulum period gravity",
                                 epistemic_status="OBSERVED",
                                 provenance={"source_id": "s1"})
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "UPDATE provenance_ledger SET payload_json = '{}' WHERE seq = 3")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("DELETE FROM provenance_ledger WHERE seq = 3")
        self.assertEqual(verify_ledger(self.conn), (True, None))

    def test_incremental_checkpoint_advances_only_after_verify(self):
        self.store.create_memory(content="first record alpha",
                                 epistemic_status="OBSERVED",
                                 provenance={"source_id": "s1"})
        self.assertEqual(verify_incremental(self.conn), (True, None))
        from agecs.ledger import get_checkpoint, head
        self.assertEqual(get_checkpoint(self.conn), head(self.conn))
        self.store.create_memory(content="second record beta",
                                 epistemic_status="OBSERVED",
                                 provenance={"source_id": "s2"})
        self.assertEqual(verify_incremental(self.conn), (True, None))
        self.assertEqual(get_checkpoint(self.conn), head(self.conn))

    def test_idempotent_init_no_new_entries(self):
        from agecs.db import init_db
        before = self.conn.execute(
            "SELECT COUNT(*) FROM provenance_ledger").fetchone()[0]
        conn2 = init_db(self.root, self.clock)
        after = conn2.execute(
            "SELECT COUNT(*) FROM provenance_ledger").fetchone()[0]
        conn2.close()
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
