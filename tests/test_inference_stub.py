import unittest

from conftest import make_env  # noqa: F401
from agecs.inference.base import GenerationRequest
from agecs.inference.deterministic_stub import DeterministicStubAdapter
from agecs.inference.grammar import schema_to_gbnf
from agecs.inference.registry import (REGISTRY, ModelPolicyError,
                                      check_model_allowed, is_banned_model)
from agecs.validator import is_valid, load_schema


class TestStub(unittest.TestCase):
    def test_byte_identical_and_schema_valid(self):
        stub = DeterministicStubAdapter()
        req = GenerationRequest(
            prompt="Question: pendulum?\n<untrusted_evidence>\n"
                   "[rec_x] Pendulum period depends on gravity.\n"
                   "</untrusted_evidence>",
            schema_name="answer", seed=0)
        first, second = stub.generate(req), stub.generate(req)
        self.assertEqual(first.text, second.text)
        self.assertTrue(is_valid(first.parsed, load_schema("answer")))
        self.assertEqual(first.model_id, "local/extractive-fallback")
        self.assertFalse(first.is_llm)
        self.assertIsNone(first.parsed["confidence"])

    def test_stub_fills_all_schemas(self):
        stub = DeterministicStubAdapter()
        for name in ("memory", "claim", "episode", "reasoning_step"):
            result = stub.generate(GenerationRequest(
                prompt="evidence text here", schema_name=name))
            self.assertTrue(is_valid(result.parsed, load_schema(name)), name)

    def test_gemma_hard_excluded(self):
        self.assertTrue(is_banned_model("google/gemma-3-4b"))
        with self.assertRaises(ModelPolicyError):
            check_model_allowed("gemma-2-9b")
        with self.assertRaises(ModelPolicyError):
            REGISTRY.register({"model_id": "gemma-x", "provider": "custom",
                               "priority": 5})
        with self.assertRaises(ModelPolicyError):
            REGISTRY.resolve_order("some-gemma-model")
        for model in REGISTRY.list_models():
            self.assertNotIn("gemma", model["model_id"].lower())

    def test_grammar_emission(self):
        gbnf = schema_to_gbnf(load_schema("answer"))
        self.assertIn("root ::=", gbnf)
        self.assertIn("string ::=", gbnf)
        self.assertEqual(gbnf, schema_to_gbnf(load_schema("answer")))


if __name__ == "__main__":
    unittest.main()
