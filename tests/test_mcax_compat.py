import copy
import hashlib
import json
import unittest

from conftest import make_env
from agecs.canonical import canonical_json
from agecs.mcax.envelope import (ENVELOPE_FIELDS, build_envelope,
                                 metadata_hash, verify_envelope)
from agecs.mcax.records import export_ndjson, import_ndjson
from agecs.memory.store import MemoryStore
from agecs.validator import is_valid, load_schema


def sample_record():
    return {
        "record_id": "rec_test123", "tenant_id": "default",
        "domain_id": "physics", "record_type": "measurement",
        "content": "Pendulum period depends on gravity.",
        "entity_ids": [], "epistemic_status": "OBSERVED",
        "confidence": None,
        "provenance": {"source_id": "lab-1", "source_type": "manual"},
        "attributes": {}, "relationships": [], "dimensions": {},
        "schema_version": "1.0", "acl": {}, "layer": 3, "importance": 0.5,
        "valid_from": None, "valid_until": None, "archived": False,
        "superseded_by": None,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z", "version": 1,
    }


class TestEnvelope(unittest.TestCase):
    def test_build_verify_and_hash_recomputation(self):
        space = {"space_id": "euclidean-hash-v1", "geometry": "euclidean",
                 "model": "hashing-tf", "version": "1", "dim": 64}
        env = build_envelope(sample_record(), space)
        self.assertEqual(set(env), set(ENVELOPE_FIELDS))
        self.assertEqual(verify_envelope(env), [])
        self.assertTrue(is_valid(env, load_schema("envelope")))
        # Independent recomputation, MCA-X canonical form.
        body = {k: v for k, v in env.items() if k != "metadata_hash"}
        expected = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":"), default=str).encode()
        ).hexdigest()
        self.assertEqual(env["metadata_hash"], expected)
        self.assertEqual(metadata_hash(env), expected)

    def test_tamper_detection(self):
        space = {"space_id": "euclidean-hash-v1", "geometry": "euclidean",
                 "model": "hashing-tf", "version": "1", "dim": 64}
        env = build_envelope(sample_record(), space)
        tampered = copy.deepcopy(env)
        tampered["epistemic_status"] = "VERIFIED"
        errors = verify_envelope(tampered)
        self.assertTrue(any("metadata_hash" in e for e in errors))

    def test_canonical_json_is_mcax_byte_compatible(self):
        obj = {"b": "café", "a": 1}
        self.assertEqual(
            canonical_json(obj),
            json.dumps(obj, sort_keys=True, separators=(",", ":"),
                       default=str))
        self.assertIn("\\u00e9", canonical_json(obj))  # ensure_ascii=True


class TestRecordRoundTrip(unittest.TestCase):
    def test_export_import_export_byte_stable(self):
        tmp1, root1, config1, clock1, conn1, store1 = make_env()
        tmp2, root2, config2, clock2, conn2, store2 = make_env()
        try:
            store1.create_memory(
                content="Pendulum period depends on gravity.",
                epistemic_status="OBSERVED",
                provenance={"source_id": "lab-1"})
            store1.create_memory(
                content="Photosynthesis converts sunlight in plants.",
                epistemic_status="INFERRED",
                provenance={"source_id": "model-x"})
            exported = export_ndjson(store1)
            for line in exported.splitlines():
                record = json.loads(line)
                self.assertTrue(
                    is_valid(record, load_schema("mca_x_record")), line)
                self.assertEqual(len(record["embeddings"]), 2)
                for embedding in record["embeddings"]:
                    self.assertEqual(
                        verify_envelope(embedding["metadata_envelope"]), [])
                    self.assertEqual(
                        embedding["metadata_hash"],
                        embedding["metadata_envelope"]["metadata_hash"])
            imported = import_ndjson(store2, exported)
            self.assertEqual(len(imported), 2)
            self.assertEqual(export_ndjson(store2), exported)
            # Re-import is idempotent.
            import_ndjson(store2, exported)
            self.assertEqual(export_ndjson(store2), exported)
        finally:
            conn1.close(); conn2.close()
            tmp1.cleanup(); tmp2.cleanup()


if __name__ == "__main__":
    unittest.main()
