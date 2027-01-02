import unittest

from doughjo import calc, errors


def ingredient(ident, role, mass_g):
    return {"id": ident, "role": role, "mass_g": mass_g}


# Brief section 8: the ten-roll reference experiment.
TEN_ROLLS = [
    ingredient("flour", "flour", 500),
    ingredient("water", "water", 300),
    ingredient("salt", "salt", 10),
    ingredient("yeast", "yeast", 12.5),
    ingredient("butter", "fat", 7.5),
    ingredient("active-malt", "other", 5),
    ingredient("malt-extract", "other", 15),
]


class Base(unittest.TestCase):
    def assertInvalid(self, needle, call, *args, **kwargs):
        with self.assertRaises(errors.DoughjoError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, "invalid")
        self.assertIn(needle, caught.exception.message)


class BakersPercentagesTest(Base):
    def test_ten_roll_fixture(self):
        self.assertEqual(
            calc.bakers_percentages(TEN_ROLLS),
            {
                "flour_g": 500.0,
                "total_g": 850.0,
                "percentages": {"flour": 100.0, "water": 60.0, "salt": 2.0, "yeast": 2.5,
                                "butter": 1.5, "active-malt": 1.0, "malt-extract": 3.0},
                "total_percent": 170.0,
            },
        )

    def test_two_flours_share_the_hundred(self):
        result = calc.bakers_percentages(
            [ingredient("a", "flour", 300), ingredient("b", "flour", 100),
             ingredient("water", "water", 260)])
        self.assertEqual(result["percentages"], {"a": 75.0, "b": 25.0, "water": 65.0})

    def test_zero_or_no_flour(self):
        self.assertInvalid("flour", calc.bakers_percentages, [ingredient("f", "flour", 0)])
        self.assertInvalid("flour", calc.bakers_percentages, [ingredient("w", "water", 10)])

    def test_bad_ingredients(self):
        flour = ingredient("flour", "flour", 500)
        self.assertInvalid("ingredients", calc.bakers_percentages, [])
        self.assertInvalid("ingredients", calc.bakers_percentages, None)
        self.assertInvalid("ingredient", calc.bakers_percentages, ["flour"])
        self.assertInvalid("id", calc.bakers_percentages, [{"role": "flour", "mass_g": 1}])
        self.assertInvalid("flour", calc.bakers_percentages, [flour, flour])
        for mass in (None, -1, True, "10", float("nan"), float("inf")):
            with self.subTest(mass=mass):
                self.assertInvalid(
                    "salt", calc.bakers_percentages, [flour, ingredient("salt", "salt", mass)])


class HydrationTest(Base):
    def test_counts_water_and_flour_and_names_the_rest(self):
        result = calc.hydration(TEN_ROLLS)
        self.assertEqual(result["percent"], 60.0)
        self.assertEqual((result["water_g"], result["flour_g"]), (300.0, 500.0))
        self.assertEqual(result["uncounted_ingredients"],
                         ["salt", "yeast", "butter", "active-malt", "malt-extract"])
        self.assertIn("not counted", result["note"])

    def test_no_note_when_everything_is_counted(self):
        result = calc.hydration([ingredient("f", "flour", 100), ingredient("w", "water", 65)])
        self.assertEqual((result["percent"], result["uncounted_ingredients"], result["note"]),
                         (65.0, [], None))

    def test_no_water_ingredient_is_not_zero_percent(self):
        self.assertInvalid("water", calc.hydration,
                           [ingredient("f", "flour", 100), ingredient("milk", "milk", 65)])

    def test_zero_flour(self):
        self.assertInvalid("flour", calc.hydration, [ingredient("w", "water", 65)])


class ScaleTest(Base):
    def masses(self, result):
        return {item["id"]: item["mass_g"] for item in result["ingredients"]}

    def test_ten_pieces_of_85_g_reconcile(self):
        double = [dict(item, mass_g=item["mass_g"] * 2) for item in TEN_ROLLS]
        result = calc.scale(double, pieces=10, piece_g=85, rounding_g=1)
        # 12.5 g and 7.5 g round half up.
        self.assertEqual(self.masses(result), {
            "flour": 500.0, "water": 300.0, "salt": 10.0, "yeast": 13.0, "butter": 8.0,
            "active-malt": 5.0, "malt-extract": 15.0})
        self.assertEqual(result["total_g"], sum(self.masses(result).values()))
        self.assertEqual(result["total_g"], 851.0)
        self.assertEqual(result["target_total_g"], 850.0)
        self.assertEqual(result["rounding_difference_g"], 1.0)
        self.assertEqual(result["rounding_g"], 1.0)

    def test_from_flour_mass_with_default_step(self):
        result = calc.scale(TEN_ROLLS, flour_g=1000)
        self.assertEqual(self.masses(result)["yeast"], 25.0)
        self.assertEqual((result["flour_g"], result["total_g"], result["rounding_difference_g"]),
                         (1000.0, 1700.0, 0.0))
        self.assertEqual(result["rounding_g"], 0.1)

    def test_from_total_mass_has_no_float_noise(self):
        result = calc.scale(TEN_ROLLS, dough_g=1000, rounding_g=0.1)
        self.assertEqual(self.masses(result)["flour"], 588.2)
        self.assertEqual(self.masses(result)["water"], 352.9)
        self.assertEqual(result["total_g"], 999.9)
        self.assertEqual(result["rounding_difference_g"], -0.1)

    def test_keeps_other_fields_and_leaves_input_alone(self):
        source = [dict(TEN_ROLLS[0], name="Type 550", optional=False)]
        result = calc.scale(source, flour_g=250)
        self.assertEqual(result["ingredients"], [
            {"id": "flour", "role": "flour", "name": "Type 550", "optional": False,
             "mass_g": 250.0}])
        self.assertEqual(source[0]["mass_g"], 500)

    def test_exactly_one_target(self):
        for targets in ({}, {"flour_g": 1, "dough_g": 2}, {"pieces": 10}, {"piece_g": 85},
                        {"flour_g": 500, "piece_g": 85}):
            with self.subTest(targets=targets):
                self.assertInvalid("target", calc.scale, TEN_ROLLS, **targets)

    def test_bad_targets_and_step(self):
        for name, targets in (
            ("flour_g", {"flour_g": 0}), ("dough_g", {"dough_g": -1}),
            ("pieces", {"pieces": 1.5, "piece_g": 85}), ("pieces", {"pieces": 0, "piece_g": 85}),
            ("piece_g", {"pieces": 2, "piece_g": 0}),
            ("rounding_g", {"flour_g": 500, "rounding_g": 0}),
            ("rounding_g", {"flour_g": 500, "rounding_g": None}),
        ):
            with self.subTest(targets=targets):
                self.assertInvalid(name, calc.scale, TEN_ROLLS, **targets)

    def test_a_step_that_rounds_an_ingredient_away_is_refused(self):
        self.assertInvalid("salt", calc.scale, TEN_ROLLS, flour_g=500, rounding_g=25)

    def test_zero_flour(self):
        self.assertInvalid("flour", calc.scale, [ingredient("w", "water", 1)], dough_g=10)


class NotInThePiecesTest(Base):
    EXTRA = [{**ingredient("fat", "fat", 1500), "in_pieces": False},
             {**ingredient("dusting", "flour", 30), "in_pieces": False},
             {**ingredient("bath", "water", 2000), "in_pieces": False}]
    IDS = ["fat", "dusting", "bath"]

    def test_no_figure_counts_them_and_they_are_named(self):
        for function in (calc.bakers_percentages, calc.hydration):
            with self.subTest(function.__name__):
                self.assertEqual(function(TEN_ROLLS + self.EXTRA),
                                 {**function(TEN_ROLLS), "not_in_pieces": self.IDS})

    def test_true_is_the_default(self):
        said = [{**item, "in_pieces": True} for item in TEN_ROLLS]
        self.assertEqual(calc.bakers_percentages(said), calc.bakers_percentages(TEN_ROLLS))

    def test_scaling_leaves_them_as_they_are_and_says_so(self):
        for target in ({"flour_g": 1000}, {"dough_g": 500}, {"pieces": 20, "piece_g": 85}):
            with self.subTest(target=target):
                plain = calc.scale(TEN_ROLLS, **target)
                found = calc.scale(self.EXTRA + TEN_ROLLS, **target)
                self.assertEqual(found.pop("ingredients"), self.EXTRA + plain.pop("ingredients"))
                self.assertEqual(found.pop("not_scaled"), self.IDS)
                self.assertIn("as they are", found.pop("note"))
                self.assertEqual(found, plain)

    def test_flour_has_to_count(self):
        self.assertInvalid("flour", calc.bakers_percentages, self.EXTRA)

    def test_only_true_or_false(self):
        for wrong in (None, 0, "no"):
            self.assertInvalid("in_pieces of 'a'", calc.bakers_percentages,
                               [{**ingredient("a", "flour", 1), "in_pieces": wrong}])


class HugeNumberTest(Base):
    def test_an_integer_too_large_for_a_float_is_invalid(self):
        self.assertInvalid("target_c", calc.water_temperature, 10**400, 20, 20, 1)
        self.assertInvalid("mass_g", calc.hydration, [ingredient("a", "flour", 10**400)])


class BakeLossTest(Base):
    def test_same_cohort(self):
        self.assertEqual(round(calc.bake_loss(85, 71.4, "a", "a"), 1), 16.0)

    def test_cohorts_must_match(self):
        for cohorts in (("a", "b"), (None, "a"), ("a", None), (None, None), ("", ""), (1, 1)):
            with self.subTest(cohorts=cohorts):
                self.assertInvalid("cohort", calc.bake_loss, 85, 71.4, *cohorts)

    def test_bad_masses(self):
        self.assertInvalid("input_g", calc.bake_loss, None, 71.4, "a", "a")
        self.assertInvalid("input_g", calc.bake_loss, 0, 0, "a", "a")
        self.assertInvalid("cooled_g", calc.bake_loss, 85, None, "a", "a")
        self.assertInvalid("cooled_g", calc.bake_loss, 85, 0, "a", "a")
        self.assertInvalid("cooled_g", calc.bake_loss, 85, 86, "a", "a")


class WaterTemperatureTest(Base):
    def test_three_factor_model(self):
        self.assertEqual(
            calc.water_temperature(25, 25.5, 22, 7.5),
            {
                "water_c": 20.0,
                "model": "three_factor",
                "formula": "3 * target_c - flour_c - room_c - friction_c",
                "inputs": {"target_c": 25.0, "flour_c": 25.5, "room_c": 22.0, "friction_c": 7.5},
            },
        )

    def test_every_factor_is_required(self):
        names = ("target_c", "flour_c", "room_c", "friction_c")
        for index, name in enumerate(names):
            values = [25, 25, 22, 7]
            values[index] = None
            with self.subTest(name=name):
                self.assertInvalid(name, calc.water_temperature, *values)


class ConvertYeastTest(Base):
    def test_applies_the_stated_factor(self):
        self.assertEqual(
            calc.convert_yeast(12.5, "fresh", "instant", 0.33, "package of brand X"),
            {"mass_g": 4.125, "yeast_type": "instant",
             "from": {"mass_g": 12.5, "yeast_type": "fresh"},
             "factor": 0.33, "factor_source": "package of brand X"},
        )

    def test_nothing_is_assumed(self):
        good = {"mass_g": 10, "source": "fresh", "target": "active_dry", "factor": 0.4,
                "factor_source": "label"}
        for name, value in (
            ("mass_g", None), ("source", None), ("source", "dry"), ("target", "dried"),
            ("target", "fresh"), ("factor", None), ("factor", 0),
            ("factor_source", None), ("factor_source", "  "),
        ):
            with self.subTest(name=name, value=value):
                self.assertInvalid(name, calc.convert_yeast, **dict(good, **{name: value}))


if __name__ == "__main__":
    unittest.main()
