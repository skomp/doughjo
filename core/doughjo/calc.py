"""Baking calculations. A missing or impossible input is ``invalid``, never 0 or NaN.

Ingredients are mappings with ``id``, ``role`` and ``mass_g``; other keys are kept.
The roles ``flour`` and ``water`` count towards flour and water mass. An ingredient with
``in_pieces: false`` counts nowhere: it is used beside the pieces, or added to them later.
"""

import math
from decimal import ROUND_HALF_UP, Decimal

from .errors import DoughjoError

YEAST_TYPES = ("fresh", "active_dry", "instant")
DEFAULT_ROUNDING_G = 0.1


def _invalid(message):
    return DoughjoError("invalid", message)


def _number(value, name) -> Decimal:
    if value is None:
        raise _invalid(f"{name} is required")
    refusal = _invalid(f"{name} must be a finite number")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise refusal
    try:
        finite = math.isfinite(value)
    except OverflowError:  # an integer beyond the range of a float
        raise refusal from None
    if not finite:
        raise refusal
    return Decimal(str(value))


def _positive(value, name) -> Decimal:
    number = _number(value, name)
    if number <= 0:
        raise _invalid(f"{name} must be greater than 0")
    return number


def _masses(ingredients) -> list[tuple[dict, Decimal]]:
    if not isinstance(ingredients, list) or not ingredients:
        raise _invalid("ingredients must be a non-empty list")
    seen = set()
    result = []
    for item in ingredients:
        if not isinstance(item, dict):
            raise _invalid("each ingredient must be an object")
        ident = item.get("id")
        if not isinstance(ident, str) or not ident:
            raise _invalid("each ingredient needs an id")
        if ident in seen:
            raise _invalid(f"ingredient id {ident!r} is used twice")
        seen.add(ident)
        mass = _number(item.get("mass_g"), f"mass_g of {ident!r}")
        if mass < 0:
            raise _invalid(f"mass_g of {ident!r} must not be negative")
        if not isinstance(item.get("in_pieces", True), bool):
            raise _invalid(f"in_pieces of {ident!r} must be true or false")
        result.append((item, mass))
    return result


def counts(ingredient: dict) -> bool:
    """Whether it is part of what the pieces are made of, and so of every figure."""
    return ingredient.get("in_pieces", True)


def _parts(ingredients) -> tuple[list, list]:
    """The masses that count, and the ids of the others."""
    masses = _masses(ingredients)
    return ([(item, mass) for item, mass in masses if counts(item)],
            [item["id"] for item, _ in masses if not counts(item)])


def _role_mass(masses, role) -> Decimal:
    return sum((mass for item, mass in masses if item.get("role") == role), Decimal(0))


def _flour_mass(masses) -> Decimal:
    flour = _role_mass(masses, "flour")
    if flour <= 0:
        raise _invalid("there is no flour mass: give an ingredient with role 'flour'")
    return flour


def _percent(mass: Decimal, flour: Decimal) -> float:
    return round(float(mass * 100 / flour), 4)


def bakers_percentages(ingredients) -> dict:
    masses, others = _parts(ingredients)
    flour = _flour_mass(masses)
    total = sum(mass for _, mass in masses)
    return {
        "flour_g": float(flour),
        "total_g": float(total),
        "percentages": {item["id"]: _percent(mass, flour) for item, mass in masses},
        "total_percent": _percent(total, flour),
        **({"not_in_pieces": others} if others else {}),
    }


def hydration(ingredients) -> dict:
    """Water over flour, counting only those two roles and naming everything else."""
    masses, others = _parts(ingredients)
    flour = _flour_mass(masses)
    if not any(item.get("role") == "water" for item, _ in masses):
        raise _invalid("there is no water mass: give an ingredient with role 'water'")
    water = _role_mass(masses, "water")
    uncounted = [item["id"] for item, _ in masses if item.get("role") not in ("flour", "water")]
    note = "Water or flour contained in the uncounted ingredients is not counted."
    return {
        "percent": _percent(water, flour),
        "water_g": float(water),
        "flour_g": float(flour),
        "uncounted_ingredients": uncounted,
        "note": note if uncounted else None,
        **({"not_in_pieces": others} if others else {}),
    }


def scale(ingredients, *, flour_g=None, dough_g=None, pieces=None, piece_g=None,
          rounding_g=DEFAULT_ROUNDING_G) -> dict:
    """Scale to a flour mass, a dough mass, or ``pieces`` of ``piece_g`` each.

    Every mass is rounded half up to a multiple of ``rounding_g``.
    ``rounding_difference_g`` is the rounded total minus the requested one.

    An ingredient that does not count keeps its mass and is named in ``not_scaled``: how much
    of it is needed follows from the pan or the work surface, not from the mass of the pieces.
    """
    masses, others = _parts(ingredients)
    flour = _flour_mass(masses)
    total = sum(mass for _, mass in masses)
    by_pieces = pieces is not None or piece_g is not None
    if [flour_g is not None, dough_g is not None, by_pieces].count(True) != 1:
        raise _invalid("give exactly one target: flour_g, dough_g, or pieces with piece_g")
    step = _positive(rounding_g, "rounding_g")

    # The factor is kept as a fraction so that exact halves stay exact.
    if flour_g is not None:
        wanted, current = _positive(flour_g, "flour_g"), flour
    elif dough_g is not None:
        wanted, current = _positive(dough_g, "dough_g"), total
    else:
        if pieces is None or piece_g is None:
            raise _invalid("a target of pieces needs both pieces and piece_g")
        if isinstance(pieces, bool) or not isinstance(pieces, int) or pieces < 1:
            raise _invalid("pieces must be a whole number of at least 1")
        wanted, current = pieces * _positive(piece_g, "piece_g"), total

    scaled = []
    for item, mass in masses:
        units = (mass * wanted / (current * step)).to_integral_value(ROUND_HALF_UP)
        if mass > 0 and units == 0:
            raise _invalid(f"rounding_g {rounding_g} rounds {item['id']!r} away to nothing")
        scaled.append((item, units * step))
    new = {item["id"]: float(mass) for item, mass in scaled}

    target = total * wanted / current
    rounded_total = sum(mass for _, mass in scaled)
    return {
        "ingredients": [dict(item, mass_g=new.get(item["id"], item["mass_g"]))
                        for item in ingredients],
        "flour_g": float(_role_mass(scaled, "flour")),
        "total_g": float(rounded_total),
        "target_total_g": round(float(target), 4),
        "rounding_difference_g": round(float(rounded_total - target), 4),
        "rounding_g": float(step),
        **({"not_scaled": others, "note": "The ingredients in not_scaled are not part of the "
            "pieces. Their masses are left as they are: decide how much of them is needed."}
           if others else {}),
    }


def bake_loss(input_g, cooled_g, input_cohort, cooled_cohort) -> float:
    """Percent of the pre-bake mass lost by the same pieces once cooled."""
    for cohort in (input_cohort, cooled_cohort):
        if not isinstance(cohort, str) or not cohort:
            raise _invalid("both masses need a cohort naming what was weighed")
    if input_cohort != cooled_cohort:
        raise _invalid(
            f"different cohorts cannot be compared: {input_cohort!r} and {cooled_cohort!r}")
    before = _positive(input_g, "input_g")
    after = _positive(cooled_g, "cooled_g")
    if after > before:
        raise _invalid("cooled_g is greater than input_g, so this is not one cohort's bake loss")
    return _percent(before - after, before)


def water_temperature(target_c, flour_c, room_c, friction_c) -> dict:
    """The three-factor desired dough temperature model. No factor is assumed."""
    inputs = {"target_c": target_c, "flour_c": flour_c, "room_c": room_c,
              "friction_c": friction_c}
    values = {name: _number(value, name) for name, value in inputs.items()}
    water = 3 * values["target_c"] - values["flour_c"] - values["room_c"] - values["friction_c"]
    return {
        "water_c": round(float(water), 2),
        "model": "three_factor",
        "formula": "3 * target_c - flour_c - room_c - friction_c",
        "inputs": {name: float(value) for name, value in values.items()},
    }


def convert_yeast(mass_g, source, target, factor, factor_source) -> dict:
    """``mass_g`` of yeast type ``source`` as type ``target``: mass times a stated ``factor``."""
    for name, value in (("source", source), ("target", target)):
        if value not in YEAST_TYPES:
            raise _invalid(f"{name} must be one of {', '.join(YEAST_TYPES)}")
    if source == target:
        raise _invalid("target is the same yeast type as source")
    mass = _positive(mass_g, "mass_g")
    ratio = _positive(factor, "factor")
    if not isinstance(factor_source, str) or not factor_source.strip():
        raise _invalid("factor_source must say where the factor comes from")
    return {
        "mass_g": round(float(mass * ratio), 4),
        "yeast_type": target,
        "from": {"mass_g": float(mass), "yeast_type": source},
        "factor": float(ratio),
        "factor_source": factor_source,
    }
