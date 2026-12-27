import unittest

from conftest import make_env
from agecs import embeddings as emb
from agecs.memory import retrieval


class TestEmbeddings(unittest.TestCase):
    def test_determinism_and_spaces(self):
        a = emb.embed("pendulum period gravity", "euclidean-hash-v1")
        b = emb.embed("pendulum period gravity", "euclidean-hash-v1")
        self.assertEqual(a["vector"], b["vector"])
        self.assertEqual(len(a["vector"]), 64)
        p = emb.embed("pendulum period gravity", "poincare-hash-v1")
        import math
        self.assertLess(math.sqrt(sum(v * v for v in p["vector"])), 1.0)

    def test_space_compatibility_refusal(self):
        a = emb.embed("alpha beta", "euclidean-hash-v1")
        p = emb.embed("alpha beta", "poincare-hash-v1")
        with self.assertRaises(emb.IncompatibleEmbeddingError):
            emb.similarity(a, p)

    def test_int8_quantization_cosine_error_bound(self):
        texts = ["pendulum period gravity length",
                 "photosynthesis sunlight plant species",
                 "algorithm complexity graph traversal queue"]
        for text in texts:
            vec = emb.hashing_embedding(text)
            blob, norm = emb.quantize_int8(vec)
            self.assertEqual(len(blob), 64)
            restored = emb.dequantize_int8(blob)
            error = abs(emb.cosine(vec, vec) - emb.cosine(vec, restored))
            self.assertLess(error, 0.02)
            self.assertAlmostEqual(
                emb.cosine_int8(blob, vec), emb.cosine(vec, restored),
                places=6)


class TestRetrieval(unittest.TestCase):
    def setUp(self):
        self.tmp, self.root, self.config, self.clock, self.conn, self.store = make_env()
        for i, text in enumerate([
                "The pendulum period depends on length and gravity.",
                "Photosynthesis converts sunlight in plant species.",
                "Graph traversal algorithm complexity uses a queue.",
                "Pendulum swing period measurement with gravity."]):
            self.store.create_memory(content=text,
                                     epistemic_status="OBSERVED",
                                     provenance={"source_id": f"s{i}"})

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_relevant_first_and_deterministic_order(self):
        first = retrieval.search(self.conn, self.clock,
                                 "pendulum period gravity", top_k=4)
        second = retrieval.search(self.conn, self.clock,
                                  "pendulum period gravity", top_k=4)
        ids1 = [r["record_id"] for r in first["results"]]
        ids2 = [r["record_id"] for r in second["results"]]
        self.assertEqual(ids1, ids2)
        self.assertIn("pendulum", first["results"][0]["content"].lower())
        keys = [(-r["score"], r["created_at"], r["record_id"])
                for r in first["results"]]
        self.assertEqual(keys, sorted(keys))

    def test_domain_gate_hard_filter(self):
        result = retrieval.search(self.conn, self.clock, "pendulum period",
                                  domain_id="biology", top_k=4)
        for hit in result["results"]:
            self.assertEqual(hit["domain_id"], "biology")

    def test_expired_excluded_by_default_flagged_when_included(self):
        self.store.create_memory(
            content="Pendulum period old expired record gravity.",
            epistemic_status="OBSERVED", provenance={"source_id": "old"},
            valid_until="2020-01-01T00:00:00Z")
        default = retrieval.search(self.conn, self.clock,
                                   "pendulum period gravity", top_k=8)
        self.assertTrue(all(not r["expired"] for r in default["results"]))
        flagged = retrieval.search(self.conn, self.clock,
                                   "pendulum period gravity", top_k=8,
                                   include_flagged=True)
        self.assertTrue(any(r["expired"] for r in flagged["results"]))


if __name__ == "__main__":
    unittest.main()
