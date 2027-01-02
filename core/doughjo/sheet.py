"""A plan as a sheet for the kitchen, to be followed on paper by somebody who has nothing else.

It has no ids, codes or times of day, since nobody knows yet when it begins. Whatever a bundle or
a person wrote goes through ``page.text``, which escapes it.
"""

import re

from . import calc, plan as plans, schema
from .workspace import is_personal

_WORDS = {
    "en": {
        "state": "Revision {revision}, {approved}",
        "approved": "approved", "not_approved": "NOT APPROVED: nobody has agreed to it yet",
        "point": ".", "goal": "Goal", "note": "Note",
        "adapted": "A recipe of its own, not the original. It is based on: {source}",
        "emergency": "If something goes wrong",
        "stop": "If you cannot go on, switch off every source of heat.",
        "whole": "All steps together: {time}, if they take as long as usual",
        "at_least": "at least {time}", "between": "{low} to {high}",
        "warnings": "Look out", "ingredients": "Ingredients", "optional": "optional",
        "total": "Together", "percent": "Percentages are of the mass of all flour.",
        "extra": "extra, not counted in the total",
        "extra_apart": "What is marked as extra is not counted here.",
        "percent_counted": "Percentages are of the mass of all flour in the total.",
        "water_counted": "Water in the total",
        "water": "Water, all of it", "pieces": "Pieces: {count} of {mass} g each",
        "things": "What you need", "if_there": "Helpful, but not needed",
        "step": "step {step}",
        "how_text": "The times are a guide; the signs decide. Go on when a step is ready, "
                    "and write down when it began.",
        "steps": "Steps", "takes": "Takes", "first_look": "look for the first time after {time}",
        "no_time": "not known; go by the signs", "temperature": "Temperature",
        "settings": "Settings", "ready": "Ready when",
        "begin": "Begin now", "begin_later": "Begin {time} after the start of this step",
        "serves": "takes {time}, must be ready before {step}",
        "began": "Began at", "ended": "Ended at",
        "left_out": "Not on this sheet", "profile": "the profile", "free notes": "free notes",
    },
    "de": {
        "state": "Revision {revision}, {approved}",
        "approved": "freigegeben",
        "not_approved": "NICHT FREIGEGEBEN: Noch hat niemand zugestimmt",
        "point": ",", "goal": "Ziel", "note": "Notiz",
        "adapted": "Ein eigenständiges Rezept, nicht das Original. Grundlage: {source}",
        "emergency": "Wenn etwas schiefgeht",
        "stop": "Wenn du nicht weitermachen kannst, schalte jede Hitzequelle aus.",
        "whole": "Alle Schritte zusammen: {time}, wenn sie so lange dauern wie üblich",
        "at_least": "mindestens {time}", "between": "{low} bis {high}",
        "warnings": "Darauf achten", "ingredients": "Zutaten", "optional": "nicht unbedingt nötig",
        "total": "Zusammen", "percent": "Die Prozente beziehen sich auf die gesamte Mehlmenge.",
        "extra": "extra, zählt nicht zur Gesamtmenge",
        "extra_apart": "Was als extra bezeichnet ist, zählt hier nicht mit.",
        "percent_counted": "Die Prozente beziehen sich auf das Mehl in der Gesamtmenge.",
        "water_counted": "Wasser in der Gesamtmenge",
        "water": "Wasser insgesamt", "pieces": "Stücke: {count} zu je {mass} g",
        "things": "Was du brauchst", "if_there": "Hilfreich, aber nicht nötig",
        "step": "Schritt {step}",
        "how_text": "Die Zeiten sind ein Anhalt, die Anzeichen entscheiden. Mach weiter, wenn "
                    "ein Schritt fertig ist, und schreib auf, wann er begonnen hat.",
        "steps": "Schritte", "takes": "Dauer",
        "first_look": "zum ersten Mal nachsehen nach {time}",
        "no_time": "nicht bekannt; richte dich nach den Anzeichen", "temperature": "Temperatur",
        "settings": "Einstellungen", "ready": "Fertig, wenn",
        "begin": "Jetzt beginnen", "begin_later": "{time} nach Beginn dieses Schritts beginnen",
        "serves": "dauert {time}, muss vor {step} fertig sein",
        "began": "Begonnen um", "ended": "Fertig um",
        "left_out": "Nicht auf diesem Blatt", "profile": "das Profil",
        "free notes": "freie Notizen",
    },
}

# What the findings of a plan say, without the ids that their own messages have.
_WARNINGS = {
    "en": {
        "pieces_exceed_total": "{pieces} pieces of {piece_mass_g} g need {pieces_total_g} g, and "
                               "the ingredients are only {ingredients_total_g} g.",
        "pieces_below_total": "{pieces} pieces of {piece_mass_g} g need {pieces_total_g} g. The "
                              "ingredients are {ingredients_total_g} g, so some is left over.",
        "preparation_timing_unknown": "“{item}” takes {minutes} min. Nobody can say whether it is "
                                      "ready before {step}: begin it early enough.",
        "preparation_too_late": "“{item}” takes {minutes} min, but {step} can begin "
                                "{available_minutes} min after it is started.",
        "preparation_temperature_differs": "“{item}” is set to {temperature} °C, but {step} needs "
                                           "{step_temperature} °C.",
        "equipment_unavailable": "You said that you do not have this, and it is needed: {item}.",
        "equipment_unknown": "Check that you have this: {item}.",
        "equipment_unknown_heated": "Check that you have this, and that it can stand "
                                    "{temperature} °C: {item}.",
        "rating_below_unheated": "{item}: you recorded that it can stand {rating} °C. The plan "
                                 "uses it in steps at up to {temperature} °C and expects that it "
                                 "does not get that hot.",
        "rating_unknown": "{item}: look at the manual or the label whether it can stand "
                          "{temperature} °C.",
        "temperature_exceeds_rating": "{item} can stand {rating} °C, and the plan uses it at up "
                                      "to {temperature} °C. Do not do that.",
        "setting_added": "“{item}” has a setting that was added for this plan and that nothing "
                         "checked: {settings}.",
        "preparation_shortened": "“{item}” was shortened to {minutes} min for this plan; "
                                 "{workflow_minutes} min are usual.",
        "recipe_from_other_version": "The recipe was made for version {recipe_version} of the "
                                     "instructions, and this plan follows {plan_version}.",
        "workflow_changed": "The recipe was written for version {recipe_version} of the "
                            "instructions, which has another process than version "
                            "{plan_version}, the one this plan follows.",
        "reference_missing": "The recipe is based on “{reference}”, which version {plan_version} "
                             "of the instructions does not describe.",
    },
    "de": {
        "pieces_exceed_total": "{pieces} Stücke zu {piece_mass_g} g brauchen {pieces_total_g} g, "
                               "die Zutaten sind aber nur {ingredients_total_g} g.",
        "pieces_below_total": "{pieces} Stücke zu {piece_mass_g} g brauchen {pieces_total_g} g. "
                              "Die Zutaten sind {ingredients_total_g} g, es bleibt also etwas "
                              "übrig.",
        "preparation_timing_unknown": "„{item}“ dauert {minutes} min. Ob das vor {step} fertig "
                                      "ist, kann niemand sagen: Fang früh genug an.",
        "preparation_too_late": "„{item}“ dauert {minutes} min, aber {step} kann schon "
                                "{available_minutes} min nach dem Start beginnen.",
        "preparation_temperature_differs": "„{item}“ ist auf {temperature} °C eingestellt, aber "
                                           "{step} braucht {step_temperature} °C.",
        "equipment_unavailable": "Du hast gesagt, dass du das nicht hast, es wird aber "
                                 "gebraucht: {item}.",
        "equipment_unknown": "Prüf, ob du das hast: {item}.",
        "equipment_unknown_heated": "Prüf, ob du das hast und ob es {temperature} °C verträgt: "
                                    "{item}.",
        "rating_below_unheated": "{item}: Du hast angegeben, dass es {rating} °C verträgt. Der "
                                 "Plan benutzt es in Schritten mit bis zu {temperature} °C und "
                                 "nimmt an, dass es selbst nicht so heiß wird.",
        "rating_unknown": "{item}: Sieh in der Anleitung oder auf dem Etikett nach, ob es "
                          "{temperature} °C verträgt.",
        "temperature_exceeds_rating": "{item} verträgt {rating} °C, der Plan benutzt es aber bei "
                                      "bis zu {temperature} °C. Mach das nicht.",
        "setting_added": "„{item}“ hat eine Einstellung, die für diesen Plan dazukam und die "
                         "nichts geprüft hat: {settings}.",
        "preparation_shortened": "„{item}“ wurde für diesen Plan auf {minutes} min gekürzt; "
                                 "üblich sind {workflow_minutes} min.",
        "recipe_from_other_version": "Das Rezept wurde für Version {recipe_version} der "
                                     "Anleitung gemacht, dieser Plan folgt {plan_version}.",
        "workflow_changed": "Das Rezept wurde für Version {recipe_version} der Anleitung "
                            "geschrieben. Die hat einen anderen Ablauf als Version "
                            "{plan_version}, der dieser Plan folgt.",
        "reference_missing": "Das Rezept beruht auf „{reference}“, das in Version {plan_version} "
                             "der Anleitung nicht beschrieben ist.",
    },
}
_LINE = "_" * 12  # to write on; between spaces it is no markup
_UNITS = {"C": "°C"}  # as a bundle writes it: as it is said
_CODE = re.compile(r"[a-z0-9]+([_-][a-z0-9]+)*")


class _Sheet:
    def __init__(self, page, plan: dict):
        code = page.language.partition("-")[0]
        self.page, self.plan, self.lines = page, plan, page.lines
        self.words = _WORDS.get(code, _WORDS["en"])
        self.warnings = _WARNINGS.get(code, _WARNINGS["en"])
        self.numbers = {step["id"]: n for n, step in enumerate(plan["steps"], 1)}
        self.titles = {item["id"]: item["title"]
                       for item in (*plan["steps"], *plan["preparations"])}
        self.counted = ("" if all(map(calc.counts, plan["recipe"]["ingredients"]))
                        else "_counted")  # the words that say so

    def strong(self, text: str) -> str:
        return f"**{text}**"

    def say(self, word: str, **values) -> str:
        return self.words[word].format(**values)

    def heading(self, word: str):
        self.lines += ["", f"## {self.words[word]}", ""]

    def number(self, value) -> str:
        return plans._number(value).replace(".", self.words["point"])

    def percent(self, value) -> str:
        return plans.percent(value).replace(".", self.words["point"])

    def time(self, minutes) -> str:
        if minutes < 120:
            return f"{self.number(minutes)} min"
        hours, rest = divmod(round(minutes), 60)
        return f"{hours} h" + (f" {rest} min" if rest else "")

    def between(self, low, high) -> str:
        shown = self.number(low) if high < 120 else self.time(low)  # "10 to 20 min"
        return self.time(high) if low == high else self.say(
            "between", low=shown, high=self.time(high))

    def spoken(self, code: str) -> str:
        """A name or value for which the bundle has no words, at least without its joints."""
        return self.page.text(re.sub("[_-]", " ", code) if _CODE.fullmatch(code) else code)

    def step(self, ident: str) -> str:
        return self.say("step", step=f"{self.numbers[ident]} "
                        f"({self.page.text(self.titles[ident])})")

    def thing(self, name: str) -> str:
        declared = self.plan["equipment"].get(name)
        return self.spoken(name) if declared is None else self.page.text(declared["title"])

    def value(self, value, unit: str | None = None) -> str:
        """A value the way it is said, a range as one, with its unit."""
        if isinstance(value, dict):
            shown = self.say("between", low=self.number(value["min"]),
                             high=self.number(value["max"]))
        else:
            shown = self.number(value) if schema.is_number(value) else self.page.text(value)
        return shown if unit is None else f"{shown} {self.page.text(_UNITS.get(unit, unit))}"

    def setting(self, name: str) -> str:
        """The title of a setting; without one, its name."""
        declared = self.plan.get("settings", {}).get(name)
        return self.spoken(name) if declared is None else self.page.text(declared["title"])

    # --- the parts ---------------------------------------------------------------------

    def changed(self) -> bool:
        """Whether a step is not as the recipe's own words were written for: they may then name
        a temperature or a time that no longer holds. A person's recipe often has the words of
        the one it was made from. What a recipe expects may do so in any case, and is left out.
        """
        recipe = self.plan["recipe"]
        return bool(self.plan["overrides"]
                    or is_personal(recipe["id"]) and recipe["step_overrides"])

    def whole(self) -> str:
        """How long all steps take together."""
        total = self.plan["schedule"]["total"]
        whole = self.between(total["usual_min"], total["usual_max"])
        if total["lower_bound"]:
            whole = self.say("at_least", time=self.time(total["usual_min"]))
        return self.say("whole", time=whole)

    def emergency(self) -> list:
        return [self.page.text(text) for text in self.plan.get("emergency", [])] or [
            self.words["stop"]]

    def top(self, record: dict):
        plan, recipe = self.plan, self.plan["recipe"]
        approved = self.words["not_approved" if record["approval"] is None else "approved"]
        self.lines += [f"# {self.page.text(recipe['title'])}", "",
                       f"> **{self.words['emergency']}**", ">",
                       *(f"> - {text}" for text in self.emergency()), "",
                       f"- {self.say('state', revision=plan['revision'], approved=approved)}"]
        if not self.changed():
            self.lines.append(f"- {self.words['goal']}: {self.page.text(recipe['goal'])}")
            self.lines += [f"- {self.page.text(entry['title'])}: "
                           f"{self.value(entry['value'], entry.get('unit'))}"
                           for entry in plans.assumptions(recipe, self.page.language)]
        if plan.get("reference"):
            source = self.page.reference(plan["reference"])
            self.lines.append(f"- {self.say('adapted', source=source)}")
        if plan.get("note"):
            self.lines.append(f"- {self.words['note']}: {self.page.text(plan['note'])}")
        self.lines.append(f"- {self.whole()}")
        self.lines += ["", self.words["how_text"]]

    def warning(self, finding: dict) -> str:
        code, values = finding["code"], finding["values"]
        shown = {}
        for key, value in values.items():
            if key == "step":
                shown[key] = self.step(value)
            elif key == "item":
                shown[key] = (self.page.text(self.titles[value]) if value in self.titles
                              else self.thing(value))
            elif key == "settings":
                shown[key] = ", ".join(map(self.setting, value))
            else:
                shown[key] = (self.number(value) if schema.is_number(value)
                              else self.page.text(value))
        if code == "equipment_unknown" and "temperature" in values:
            code = "equipment_unknown_heated"
        said = self.warnings.get(code)
        if said is None:
            return self.page.text(finding["message"])
        apart = self.counted and "ingredients_total_g" in values
        return said.format(**shown) + (f" {self.words['extra_apart']}" if apart else "")

    def ingredients(self):
        computed, recipe = self.plan["computed"], self.plan["recipe"]
        shares = computed.get("bakers_percentages", {})
        self.heading("ingredients")
        for item in recipe["ingredients"]:
            self.lines.append(
                f"- [ ] {self.page.text(item['name'])}: **{self.number(item['mass_g'])} g**"
                + (f" ({self.percent(shares[item['id']])} %)" if item["id"] in shares else "")
                + (f", {self.words['optional']}" if item["optional"] else "")
                + ("" if calc.counts(item) else f", {self.words['extra']}"))
        self.lines.append(f"- {self.words['total']}: {self.number(computed['total_g'])} g")
        if schema.is_number(computed.get("hydration_percent")):
            self.lines.append(f"- {self.words['water' + self.counted]}: "
                              f"{self.number(computed['water_g'])} g "
                              f"({self.percent(computed['hydration_percent'])} %)")
        if recipe["pieces"]:
            self.lines.append("- " + self.say(
                "pieces", count=self.number(recipe["pieces"]["count"]),
                mass=self.number(recipe["pieces"]["target_mass_g"])))
        if shares:
            self.lines += ["", self.words["percent" + self.counted]]

    def needed(self) -> tuple:
        """The names of what the steps need, and of what only helps."""
        items = (*self.plan["steps"], *self.plan["preparations"])
        needed = dict.fromkeys(name for item in items for name in item["equipment"])
        helpful = dict.fromkeys(name for item in items for name in item["optional_equipment"]
                                if name not in needed)
        return needed, helpful

    def things(self):
        needed, helpful = self.needed()
        self.heading("things")
        self.lines += [f"- [ ] {self.thing(name)}" for name in needed]
        if helpful:
            self.lines.append(f"- {self.words['if_there']}: "
                              + ", ".join(self.thing(name) for name in helpful))

    def set_to(self, settings: dict) -> list:
        lines, others = [], []
        words = plans.settings_in_words(self.plan, settings, self.page.language)
        for key, value in settings.items():
            entry = words.get(key, {})
            if key == "temperature_c":
                title = self.setting(key) if entry else self.words["temperature"]
                lines.append(self.strong(f"{title}: {self.value(value, 'C')}"))
            elif isinstance(value, str) and entry.get("value", value) == value:
                others.append(f"{self.setting(key)}: {self.spoken(value)}")  # not in the bundle
            else:
                others.append(f"{self.setting(key)}: "
                              + self.value(entry.get("value", value), entry.get("unit")))
        return lines + ([f"{self.words['settings']}: {', '.join(others)}"] if others else [])

    def starting(self, step: dict) -> list:
        """The preparations that begin during ``step``, in the order of their time."""
        return sorted((item for item in self.plan["preparations"]
                       if item["start_at"]["step"] == step["id"]),
                      key=lambda item: item["start_at"]["offset_minutes"])

    def begins(self, item: dict) -> str:
        offset = item["start_at"]["offset_minutes"]
        begin = self.say("begin_later", time=self.time(offset)) if offset else self.words["begin"]
        serves = self.say("serves", time=self.time(item["duration_minutes"]),
                          step=self.step(item["before_step"]))
        return f"{self.strong(f'{begin}: ' + self.page.text(item['title']))} ({serves})"

    def takes(self, step: dict) -> str:
        duration = step["duration_minutes"]
        takes = self.words["no_time"]
        if duration is not None:
            takes = self.between(duration["min"], duration["max"])
            if duration["earliest"] < duration["min"]:
                takes += ", " + self.say("first_look", time=self.time(duration["earliest"]))
        return f"{self.words['takes']}: {takes}"

    def preparation(self, item: dict):
        self.lines.append(f"- [ ] {self.begins(item)}")
        if item.get("instruction") is not None:
            self.lines.append(f"  - {self.page.text(item['instruction'])}")
        self.lines += [f"  - {line}" for line in self.set_to(item["settings"])]
        self.lines.append(f"  - {self.words['began']} {_LINE}")

    def one_step(self, step: dict):
        optional = f" ({self.words['optional']})" if step["optional"] else ""
        self.lines += ["", f"### {self.numbers[step['id']]}. {self.page.text(step['title'])}"
                       f"{optional}", ""]
        starting = self.starting(step)
        for item in starting:
            self.preparation(item)
        if starting:
            self.lines.append("")
        if step.get("instruction") is not None:
            self.lines += [self.page.text(step["instruction"]), ""]
        self.lines.append(f"- {self.takes(step)}")
        self.lines += [f"- {line}" for line in self.set_to(step["settings"])]
        if step["readiness"]:
            self.lines.append(f"- {self.words['ready']}:")
            self.lines += [f"  - {self.page.text(sign)}" for sign in step["readiness"]]
        self.lines += ["", f"{self.words['began']} {_LINE} {self.words['ended']} {_LINE}"]


def fill(page, record: dict) -> None:
    """Write the exported ``record`` of a plan on ``page``."""
    sheet = _Sheet(page, record["plan"])
    sheet.top(record)
    if record["findings"]:
        sheet.heading("warnings")
        sheet.lines += [f"- {sheet.warning(finding)}" for finding in record["findings"]]
    sheet.ingredients()
    sheet.things()
    sheet.heading("steps")
    del sheet.lines[-1]
    for step in record["plan"]["steps"]:
        sheet.one_step(step)
    if record["left_out"]:
        named = ", ".join(sheet.words[entry["what"]] for entry in record["left_out"])
        sheet.lines += ["", f"{sheet.words['left_out']}: {named}"]
