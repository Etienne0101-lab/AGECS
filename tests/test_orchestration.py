import unittest

from conftest import make_env
from agecs.evidence.ingest import ingest_text
from agecs.inference.base import GenerationResult, InferenceAdapter
from agecs.orchestration.stages import generate_constrained
from agecs.orchestration.state_machine import run_query
from agecs.orchestration.trace import get_trace
from agecs.validator import is_valid, load_schema


class BrokenAdapter(InferenceAdapter):
    is_llm = True

    def model_id(self):
        return "broken/model"

    def generate(self, req):
        return GenerationResult(text="not json at all", parsed=None,
                                model_id=self.model_id(),
                                prompt_hash=req.prompt_hash, is_llm=True)


class TestOrchestration(unittest.TestCase):
    def setUp(self):
        self.tmp, self.root, self.config, self.clock, self.conn, self.store = make_env()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_full_run_five_stages(self):
        ingest_text(self.store,
                    "The pendulum period depends on length and gravity.",
                    source_id="field-note")
        answer = run_query(self.conn, self.clock, self.config,
                           "What does the pendulum period depend on?")
        self.assertFalse(answer["abstained"])
        self.assertIsNone(answer["confidence"])
        self.assertEqual(answer["model_id"], "local/extractive-fallback")
        self.assertFalse(answer["is_llm"])
        public = {k: v for k, v in answer.items()
                  if k not in ("inference_fallback", "committed_record_id")}
        self.assertTrue(is_valid(public, load_schema("answer")))
        trace = get_trace(self.conn, answer["trace_id"])
        self.assertEqual([s["stage"] for s in trace["steps"]],
                         ["retrieve", "hypothesize", "verify",
                          "synthesize", "commit"])
        ledger_rows = self.conn.execute(
            "SELECT COUNT(*) FROM provenance_ledger"
            " WHERE entry_type = 'reasoning.stage'").fetchone()[0]
        self.assertEqual(ledger_rows, 5)
        # Model output stored INFERRED only, never auto-VERIFIED.
        committed = self.store.get_record(answer["committed_record_id"])
        self.assertEqual(committed["epistemic_status"], "INFERRED")

    def test_abstention_when_no_evidence(self):
        answer = run_query(self.conn, self.clock, self.config,
                           "What is the airspeed of a laden swallow?")
        self.assertTrue(answer["abstained"])
        self.assertIn("Insufficient assertable evidence", answer["answer"])

    def test_inferred_only_is_qualified_not_asserted(self):
        self.store.create_memory(
            content="Pendulum period probably depends on gravity.",
            epistemic_status="INFERRED",
            provenance={"source_id": "local/extractive-fallback"})
        answer = run_query(self.conn, self.clock, self.config,
                           "pendulum period gravity")
        self.assertTrue(answer["abstained"])
        self.assertIn("Inferred (unverified)", answer["answer"])

    def test_repair_then_abstain_on_unsatisfiable_output(self):
        obj, status, model_id, is_llm, fallback = generate_constrained(
            BrokenAdapter(), "prompt", "answer")
        self.assertIsNone(obj)
        self.assertEqual(status, "abstained")


if __name__ == "__main__":
    unittest.main()
