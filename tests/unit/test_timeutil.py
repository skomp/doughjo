import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from doughjo import errors, timeutil

BERLIN = ZoneInfo("Europe/Berlin")


class Base(unittest.TestCase):
    def assertInvalid(self, call, *args):
        with self.assertRaises(errors.DoughjoError) as caught:
            call(*args)
        self.assertEqual(caught.exception.code, "invalid")


class NowTest(Base):
    def test_is_aware_in_the_named_zone(self):
        value = timeutil.now("Europe/Berlin")
        self.assertEqual(value.tzinfo, BERLIN)
        self.assertLess(abs(value - datetime.now(timezone.utc)), timedelta(minutes=1))

    def test_unknown_zone(self):
        for name in ("Europe/Nowhere", "", "/etc/localtime", None):
            with self.subTest(name=name):
                self.assertInvalid(timeutil.now, name)


class ParseTest(Base):
    def test_offset_is_kept(self):
        value = timeutil.parse("2026-10-25T01:30:00+02:00")
        self.assertEqual(value.utcoffset(), timedelta(hours=2))
        self.assertEqual(value.replace(tzinfo=None), datetime(2026, 10, 25, 1, 30))
        self.assertEqual(timeutil.parse("2026-01-01T10:00:00Z").utcoffset(), timedelta(0))

    def test_offset_is_required(self):
        for text in ("2026-10-25T01:30:00", "2026-10-25", "yesterday", "", None, 5):
            with self.subTest(text=text):
                self.assertInvalid(timeutil.parse, text)


class RangeTest(Base):
    OUTSIDE = ("0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00")

    def test_a_timestamp_with_no_utc_equivalent_is_invalid(self):
        for text in self.OUTSIDE:
            with self.subTest(text=text):
                self.assertInvalid(timeutil.parse, text)
        self.assertEqual(timeutil.parse("0001-01-01T00:00:00Z").year, 1)

    def test_elapsed_refuses_such_a_value_too(self):
        early = datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=1)))
        aware = timeutil.parse("2026-12-30T10:00:00+01:00")
        self.assertInvalid(timeutil.elapsed, early, aware, "exact")


class ElapsedTest(Base):
    def test_exact(self):
        start = timeutil.parse("2026-12-30T10:00:00+01:00")
        end = timeutil.parse("2026-12-30T10:45:30+01:00")
        self.assertEqual(
            timeutil.elapsed(start, end, "exact"),
            {"minutes": 45.5, "precision": "exact", "reason": None},
        )

    def test_approximate_stays_approximate(self):
        start = timeutil.parse("2026-12-30T10:00:00+01:00")
        result = timeutil.elapsed(start, start + timedelta(minutes=30), "approximate")
        self.assertEqual(result, {"minutes": 30.0, "precision": "approximate", "reason": None})

    def test_physical_time_across_the_end_of_summer_time(self):
        # Berlin falls back from 03:00 to 02:00: the wall clock shows two hours, three passed.
        start = datetime(2026, 10, 25, 1, 30, tzinfo=BERLIN)
        end = datetime(2026, 10, 25, 3, 30, tzinfo=BERLIN)
        self.assertEqual(timeutil.elapsed(start, end, "exact")["minutes"], 180.0)
        parsed = timeutil.elapsed(
            timeutil.parse("2026-10-25T01:30:00+02:00"),
            timeutil.parse("2026-10-25T03:30:00+01:00"),
            "exact",
        )
        self.assertEqual(parsed["minutes"], 180.0)

    def assertUnknown(self, result):
        self.assertIsNone(result["minutes"])
        self.assertEqual(result["precision"], "unknown")
        self.assertTrue(result["reason"])

    def test_unknown_inputs_give_no_number(self):
        start = timeutil.parse("2026-12-30T10:00:00+01:00")
        self.assertUnknown(timeutil.elapsed(None, start, "exact"))
        self.assertUnknown(timeutil.elapsed(start, None, "exact"))
        self.assertUnknown(timeutil.elapsed(start, start, "unknown"))

    def test_end_before_start_gives_no_number(self):
        start = timeutil.parse("2026-12-30T10:00:00+01:00")
        self.assertUnknown(timeutil.elapsed(start, start - timedelta(seconds=1), "exact"))

    def test_refuses_naive_times_and_bad_precision(self):
        aware = timeutil.parse("2026-12-30T10:00:00+01:00")
        self.assertInvalid(timeutil.elapsed, datetime(2026, 12, 30, 9), aware, "exact")
        self.assertInvalid(timeutil.elapsed, aware, aware, "rough")


if __name__ == "__main__":
    unittest.main()
