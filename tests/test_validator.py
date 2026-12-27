import unittest

from conftest import make_env  # noqa: F401  (sets sys.path)
from agecs.validator import ValidationError, is_valid, load_schema, validate


class TestValidator(unittest.TestCase):
    def test_all_bundled_schemas_self_consistent(self):
        for name in ("memory", "claim", "episode", "reasoning_step",
                     "answer", "envelope", "mca_x_record"):
            schema = load_schema(name)
            self.assertEqual(schema["type"], "object", name)
            # Empty object must fail required checks, not crash.
            self.assertTrue(validate({}, schema), name)

    def test_nullable_confidence(self):
        schema = load_schema("memory")
        ok = {"kind": "fact", "text": "x", "confidence": None}
        self.assertTrue(is_valid(ok, schema))
        bad = {"kind": "fact", "text": "x", "confidence": 1.5}
        self.assertFalse(is_valid(bad, schema))

    def test_enum_pattern_additional(self):
        schema = {"type": "object", "required": ["a"],
                  "properties": {"a": {"enum": ["x", "y"]},
                                 "b": {"type": "string",
                                       "pattern": "^[0-9a-f]+$"}},
                  "additionalProperties": False}
        self.assertTrue(is_valid({"a": "x", "b": "abc123"}, schema))
        self.assertFalse(is_valid({"a": "z"}, schema))
        self.assertFalse(is_valid({"a": "x", "c": 1}, schema))
        self.assertFalse(is_valid({"a": "x", "b": "XYZ"}, schema))

    def test_oneof_anyof_items_bounds(self):
        schema = {"oneOf": [{"type": "string", "minLength": 3},
                            {"type": "integer", "minimum": 5}]}
        self.assertTrue(is_valid("abcd", schema))
        self.assertTrue(is_valid(7, schema))
        self.assertFalse(is_valid(3, schema))
        arr = {"type": "array", "items": {"type": "number", "maximum": 10}}
        self.assertTrue(is_valid([1, 2.5], arr))
        self.assertFalse(is_valid([1, 99], arr))
        anyof = {"anyOf": [{"type": "string"}, {"type": "boolean"}]}
        self.assertTrue(is_valid(True, anyof))
        self.assertFalse(is_valid(3, anyof))

    def test_local_ref_and_nonlocal_rejected(self):
        schema = {"type": "object",
                  "properties": {"a": {"$ref": "#/$defs/pos"}},
                  "$defs": {"pos": {"type": "integer", "minimum": 1}}}
        self.assertTrue(is_valid({"a": 2}, schema))
        self.assertFalse(is_valid({"a": 0}, schema))
        with self.assertRaises(ValidationError):
            validate({}, {"$ref": "https://example.com/schema.json"})

    def test_structured_errors(self):
        errors = validate({"kind": "nope"}, load_schema("memory"))
        self.assertTrue(all("path" in e and "message" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
