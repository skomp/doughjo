import unittest

from doughjo import errors, schema

RECIPE = {
    "type": "object",
    "required": ["name", "parts"],
    "additionalProperties": False,
    "properties": {
        "name": {"type": "string", "minLength": 1, "pattern": "^[a-z]+"},
        "parts": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/part"}},
        "note": {"type": ["string", "null"]},
    },
    "$defs": {
        "part": {
            "type": "object",
            "required": ["mass"],
            "additionalProperties": {"type": "string"},
            "properties": {
                "mass": {"type": "number", "exclusiveMinimum": 0, "maximum": 100},
                "count": {"type": "integer", "minimum": 1},
                "kind": {"enum": ["a", 1]},
                "version": {"const": 1},
            },
        }
    },
}


class ValidateTest(unittest.TestCase):
    def test_valid(self):
        instance = {"name": "ab", "note": None,
                    "parts": [{"mass": 100, "count": 1, "kind": 1, "version": 1, "x": "y"}]}
        self.assertEqual(schema.validate(instance, RECIPE), [])

    def test_messages_point_at_the_value(self):
        instance = {"name": "1", "extra": 0, "parts": [{"mass": 0, "count": 0, "x": 5}, {}]}
        self.assertEqual(
            sorted(schema.validate(instance, RECIPE)),
            sorted([
                "/name: does not match pattern ^[a-z]+",
                "/extra: property is not allowed",
                "/parts/0/mass: must be greater than 0",
                "/parts/0/count: must be at least 1",
                "/parts/0/x: expected string",
                "/parts/1/mass: required property is missing",
            ]),
        )

    def test_limits(self):
        self.assertEqual(
            schema.validate({"name": "", "parts": []}, RECIPE),
            ["/name: shorter than 1 characters", "/name: does not match pattern ^[a-z]+",
             "/parts: fewer than 1 items"],
        )
        self.assertEqual(
            schema.validate({"mass": 101}, {"$ref": "#/$defs/part", "$defs": RECIPE["$defs"]}),
            ["/mass: must be at most 100"],
        )

    def test_root_type(self):
        self.assertEqual(schema.validate([], {"type": "object"}), ["(root): expected object"])

    def test_true_is_not_an_integer_or_a_number(self):
        for kind in ("integer", "number"):
            self.assertEqual(schema.validate(True, {"type": kind}), [f"(root): expected {kind}"])
        self.assertEqual(schema.validate(True, {"type": "boolean"}), [])

    def test_a_float_is_not_an_integer(self):
        self.assertEqual(schema.validate(1.0, {"type": "integer"}), ["(root): expected integer"])

    def test_nan_is_not_a_number(self):
        self.assertEqual(
            schema.validate(float("nan"), {"type": "number"}), ["(root): expected number"]
        )

    def test_enum_and_const_tell_true_from_one(self):
        self.assertEqual(len(schema.validate(True, {"const": 1})), 1)
        self.assertEqual(len(schema.validate([True], {"enum": [[1]]})), 1)
        self.assertEqual(len(schema.validate({"a": 0}, {"const": {"a": False}})), 1)
        self.assertEqual(schema.validate(1.0, {"const": 1}), [])

    def test_a_final_dollar_matches_only_the_end_of_the_text(self):
        rule = {"pattern": "^ab$"}
        self.assertEqual(schema.validate("ab", rule), [])
        self.assertEqual(schema.validate("ab\n", rule), ["(root): does not match pattern ^ab$"])
        # An escaped dollar is a literal character; an escaped backslash leaves the anchor.
        self.assertEqual(schema.validate("5$ each", {"pattern": "5\\$"}), [])
        self.assertEqual(schema.validate("a\\", {"pattern": "a\\\\$"}), [])
        self.assertEqual(len(schema.validate("a\\\n", {"pattern": "a\\\\$"})), 1)

    def test_pointer_escaping(self):
        self.assertEqual(
            schema.validate({"a/b~c": 1}, {"additionalProperties": {"type": "string"}}),
            ["/a~1b~0c: expected string"],
        )

    def test_recursive_schema(self):
        tree = {"$ref": "#/$defs/node",
                "$defs": {"node": {"type": "object", "additionalProperties": {"$ref": "#/$defs/node"}}}}
        self.assertEqual(schema.validate({"a": {"b": {}}}, tree), [])
        self.assertEqual(schema.validate({"a": {"b": 1}}, tree), ["/a/b: expected object"])


class CheckSchemaTest(unittest.TestCase):
    def assertRefused(self, bad):
        with self.assertRaises(errors.DoughjoError) as caught:
            schema.check_schema(bad)
        self.assertEqual(caught.exception.code, "invalid")
        return caught.exception.message

    def test_accepts_the_subset(self):
        schema.check_schema(RECIPE)

    def test_unknown_keyword_is_refused_anywhere(self):
        self.assertIn("format", self.assertRefused({"format": "date"}))
        self.assertIn("maxLength", self.assertRefused(
            {"properties": {"a": {"maxLength": 1}}}))
        self.assertRefused({"$defs": {"a": {"oneOf": []}}})
        with self.assertRaises(errors.DoughjoError):
            schema.validate(1, {"format": "date"})

    def test_malformed_keyword_values(self):
        for bad in (
            [], True, {"type": "int"}, {"type": []}, {"properties": []}, {"required": "a"},
            {"required": [1]}, {"additionalProperties": 1}, {"items": [{}]}, {"enum": "a"},
            {"enum": []}, {"minimum": "1"}, {"maximum": True}, {"minLength": -1},
            {"minItems": 1.5}, {"pattern": "("}, {"pattern": 1},
            {"$ref": "#/properties/a"}, {"$ref": "#/$defs/missing"}, {"$ref": 1},
            {"properties": {"a": {"$defs": {}}}}, {"$defs": []},
        ):
            with self.subTest(schema=bad):
                self.assertRefused(bad)

    def test_a_pattern_too_large_to_compile_is_refused(self):
        self.assertIn("regular expression", self.assertRefused({"pattern": "a{99999999999}"}))

    def test_annotations_have_no_effect(self):
        annotated = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": "T", "description": "D", "type": "object",
            "properties": {"title": {"type": "string", "title": "inner", "description": "d"}},
            "$defs": {"a": {"title": "A"}},
        }
        schema.check_schema(annotated)
        self.assertEqual(schema.validate({"title": "x"}, annotated), [])
        self.assertEqual(schema.validate({"title": 1}, annotated), ["/title: expected string"])

    def test_ref_cycle_without_progress_is_refused(self):
        self.assertRefused({"$ref": "#/$defs/a", "$defs": {"a": {"$ref": "#/$defs/b"},
                                                           "b": {"$ref": "#/$defs/a"}}})


if __name__ == "__main__":
    unittest.main()
