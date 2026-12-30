import time
import unittest
from unittest import mock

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

    def test_every_unescaped_dollar_means_the_end_of_the_text(self):
        def matches(pattern, text):
            return schema.validate(text, {"pattern": pattern}) == []

        self.assertTrue(matches("^a$|^b$", "a"))
        self.assertTrue(matches("^a$|^b$", "b"))
        for pattern, text in (("^a$|^b$", "a\n"), ("^(a$|c)", "a\n"), ("(?m)^a$", "a\nb"),
                              ("(?#[)a$", "a\n"), ("(?x) a  # [\n $", "a\n"),
                              ("[]$]b$", "$b\n"), ("[^]\n]$", "x\n")):
            with self.subTest(pattern=pattern):
                self.assertFalse(matches(pattern, text))
        for pattern, text in (("[$]", "$"), ("[]$]", "$"), ("[^]$]", "a"), ("[\\]$]", "$"),
                              ("\\$x", "$x")):
            with self.subTest(pattern=pattern):
                self.assertTrue(matches(pattern, text))

    def test_work_is_bounded(self):
        explosive = {"$ref": "#/$defs/a", "$defs": {
            "a": {"$ref": "#/$defs/b", "additionalProperties": {"$ref": "#/$defs/a"}},
            "b": {"additionalProperties": {"$ref": "#/$defs/a"}}}}
        value = {}
        for _ in range(40):
            value = {"x": value}
        for instance, rules in (
                (value, explosive),
                ([0] * 2000, {"items": {"enum": list(range(1, 2000))}}),
                ([{}] * 2000, {"items": {"required": [str(n) for n in range(2000)]}})):
            with self.assertRaises(errors.DoughjoError) as caught:
                schema.validate(instance, rules)
            self.assertEqual(caught.exception.code, "invalid")
            self.assertIn("too much work", caught.exception.message)
        self.assertEqual(schema.validate([1] * 20000, {"items": {"type": "integer"}}), [])

    def test_numbers_beyond_the_float_range_are_not_numbers(self):
        for kind in ("number", "integer"):
            self.assertEqual(schema.validate(10**400, {"type": kind}), [f"(root): expected {kind}"])
        self.assertTrue(schema.is_number(10**300))
        self.assertFalse(schema.is_number(-(10**400)))

    def test_faults_keep_pointer_and_problem_apart(self):
        rules = {"additionalProperties": {"type": "string"}}
        self.assertEqual(schema.faults({"a: b": 1}, rules), [("/a: b", "expected string")])
        self.assertEqual(schema.faults(1, {"type": "string"}), [("", "expected string")])

    def test_long_values_are_shortened_in_messages(self):
        message, = schema.validate(1, {"const": "x" * 10000})
        self.assertLess(len(message), 120)

    def test_a_long_value_is_shortened_once_per_schema_node(self):
        for rules in ({"items": {"const": "x" * 10000}}, {"items": {"enum": ["x" * 10000]}}):
            with self.subTest(rules=list(rules["items"])):
                with mock.patch.object(schema._shown, "repr", wraps=schema._shown.repr) as shown:
                    found = schema.validate([1] * 50, rules)
                self.assertEqual(len(found), 50)
                self.assertEqual(shown.call_count, 1)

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

    def test_a_pattern_has_at_most_200_characters(self):
        schema.check_schema({"pattern": "a" * 200})
        self.assertIn("200", self.assertRefused({"pattern": "a" * 201}))

    def test_a_long_chain_of_refs_is_checked_in_linear_time(self):
        defs = {f"d{n}": {"$ref": f"#/$defs/d{n + 1}"} for n in range(30000)}
        defs["d30000"] = {}
        started = time.process_time()
        schema.check_schema({"$defs": defs})
        self.assertLess(time.process_time() - started, 5)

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
