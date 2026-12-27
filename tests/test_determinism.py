import re
import unittest
from pathlib import Path

from conftest import make_env
from agecs.evidence.ingest import ingest_text
from agecs.orchestration.state_machine import run_query

PACKAGE = Path(__file__).resolve().parent.parent / "agecs"


def _sequence():
    tmp, root, config, clock, conn, store = make_env()
    try:
        ingest_text(store, "The pendulum period depends on gravity.",
                    source_id="note-1")
        ingest_text(store, "Photosynthesis converts sunlight in plants.",
                    source_id="note-2")
        answer = run_query(conn, clock, config,
                           "What does the pendulum period depend on?")
        hashes = [r[0] for r in conn.execute(
            "SELECT entry_hash FROM provenance_ledger ORDER BY seq ASC")]
        return hashes, answer["trace_id"], answer["answer"]
    finally:
        conn.close()
        tmp.cleanup()


class TestDeterminism(unittest.TestCase):
    def test_byte_identical_ledger_across_fresh_dbs(self):
        hashes1, trace1, answer1 = _sequence()
        hashes2, trace2, answer2 = _sequence()
        self.assertEqual(hashes1, hashes2)
        self.assertEqual(trace1, trace2)
        self.assertEqual(answer1, answer2)
        self.assertGreater(len(hashes1), 10)

    def test_forbidden_ambient_entropy_and_clocks(self):
        forbidden = [
            (r"datetime\.utcnow", "utcnow"),
            (r"\btime\.time\s*\(", "wall-clock reads outside clock.py"),
            (r"\bos\.urandom\b", "ambient entropy in persisted values"),
            (r"\buuid\b", "uuid ids"),
            (r"\bsecrets\b", "ambient entropy module"),
            (r"\brandom\b", "unseeded randomness"),
        ]
        offenders = []
        for path in sorted(PACKAGE.rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            for pattern, label in forbidden:
                if re.search(pattern, text):
                    offenders.append(f"{path.name}: {label}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
