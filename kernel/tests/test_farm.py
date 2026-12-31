import sys
import io
import random
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from fractions import Fraction
from itertools import permutations
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cetra_kernel as kernel
from cetra_kernel.farm import (
    TableError,
    assert_comparisons,
    check,
    compare,
    definition,
    explain,
    farms,
    traps,
)
from cetra_kernel.farm.__main__ import main
from cetra_kernel.farm.types import metrics

METRICS = [(farm, metric) for farm in farms() for metric in metrics(farm)]


def naive(rows):
    return rows[-1]["value"] - rows[0]["value"]


def own_names(farm, metric):
    return {item: item for item in definition(farm, metric)["names"]}


def write(folder, text, encoding="utf-8"):
    path = Path(folder) / "table.csv"
    path.write_bytes(text.encode(encoding))
    return path


class FarmTypes(unittest.TestCase):
    def test_every_trap_reverses_the_total_or_supports_no_number(self):
        for farm, metric in METRICS:
            for trap in traps(farm, metric):
                with self.subTest(farm=farm, metric=metric, trap=trap["name"]):
                    answer = compare(trap["rows"], farm, metric)[0]
                    if trap["expect"] == "hold":
                        self.assertIsNone(answer["value"])
                        self.assertTrue(answer["reasons"])
                    else:
                        self.assertGreater(answer["reported"], 0)
                        self.assertEqual(answer["value"] > 0, trap["expect"] == "up")
                        self.assertEqual(answer["reversed"], trap["expect"] == "down")

    def test_checker_rejects_raw_differences_and_constant_holds(self):
        for farm, metric in METRICS:
            with self.subTest(farm=farm, metric=metric):
                options = {"columns": own_names(farm, metric), "make": list}
                raw = check(naive, farm, metric, **options)
                self.assertEqual(raw[0]["result"], "passed")
                self.assertEqual({r["result"] for r in raw[1:]}, {"misled"})
                silent = check(lambda rows: None, farm, metric, **options)
                for r in silent:
                    self.assertEqual(
                        r["result"], "passed" if r["expect"] == "hold" else "missed"
                    )
                assert_comparisons(
                    lambda rows: compare(rows, farm, metric)[0]["value"],
                    farm,
                    metric,
                    **options,
                )
                with self.assertRaisesRegex(AssertionError, "expected"):
                    assert_comparisons(naive, farm, metric, **options)

    def test_checker_separates_refusals_bugs_and_missing_columns(self):
        def refuse(rows):
            if rows[0]["trees"] != rows[1]["trees"]:
                raise ValueError("different trees")
            return rows[1]["missing"]

        names = {"group": "g", "at": "d", "value": "v", "trees": "trees"}
        report = {
            r["trap"]: r
            for r in check(
                refuse,
                "orchard",
                columns=names,
                make=list,
                hold_exceptions=(ValueError,),
            )
        }
        self.assertEqual(report["trees_changed"]["result"], "missed")
        self.assertEqual(report["comparable"]["result"], "error")
        self.assertEqual(report["stage_changed"]["result"], "not_visible")
        with self.assertRaises(ValueError):
            check(naive, "orchard", columns={"tree": "trees"})


class Tables(unittest.TestCase):
    def test_plain_japanese_weekly_sheet(self):
        text = (
            "日付,ハウス,品種,調査株数,着果数\n"
            "2026/12/21,1号棟,桃太郎,12,140\n"
            "2026/12/7,1号棟,桃太郎,10,112\n"
            "2026/12/14,1号棟,桃太郎,12,128\n"
        )
        for encoding in ("utf-8", "utf-8-sig", "cp932"):
            with tempfile.TemporaryDirectory() as folder:
                path = write(folder, text, encoding)
                first, second = compare(path, "greenhouse_vegetables", "visible_fruit")
        self.assertEqual((first["value"], first["reported"]), (-0.53, 16))
        self.assertTrue(first["reversed"])
        self.assertEqual(first["assumed"], ["method", "cycle", "survey"])
        self.assertEqual((second["from"], second["value"]), ("2026-12-14", 1))
        self.assertIn("合計とは増減が逆", explain(first, "ja"))
        self.assertIn("not recorded: method", explain(first))

    def test_period_end_convention_is_explicit_for_gaps(self):
        def milk(*ends, period_end=None):
            return compare(
                [
                    {
                        "barn": "B",
                        "start": "2026-06-01",
                        "end": ends[0],
                        "cows": 40,
                        "milk_kg": "8,400",
                    },
                    {
                        "barn": "B",
                        "start": "2026-06-08",
                        "end": ends[1],
                        "cows": 40,
                        "milk_kg": "11,600",
                    },
                ],
                "dairy",
                period_end=period_end,
            )[0]

        self.assertEqual(
            milk("2026-06-07", "2026-06-17", period_end="inclusive")["value"], -1
        )
        self.assertEqual(milk("2026-06-08", "2026-06-18")["value"], -1)
        self.assertEqual(
            milk("2026-06-06", "2026-06-17")["reasons"][0]["code"],
            "end_convention_required",
        )
        self.assertEqual(
            milk("2026-06-09", "2026-06-17")["reasons"][0]["code"], "periods_overlap"
        )

    def test_rice_uses_area_and_moisture(self):
        rows = [
            {"圃場": "F1", "年産": 2025, "面積(a)": 30, "水分": 15, "収量(kg)": 1620},
            {
                "圃場": "F1",
                "年産": "2026年産",
                "面積(a)": 30,
                "水分": 20,
                "収量(kg)": 1680,
            },
        ]
        answer = compare(rows, "paddy")[0]
        self.assertEqual(Fraction(answer["exact"]), Fraction(1680 * 80, 85 * 3) - 540)
        self.assertEqual((answer["unit"], answer["reversed"]), ("kg/10a", True))
        hectares = [
            {("面積(ha)" if k == "面積(a)" else k): v for k, v in r.items()} for r in rows
        ]
        held = compare(hectares, "paddy")[0]
        self.assertEqual(
            held["reasons"], [{"code": "denominator_missing", "field": "area"}]
        )

    def test_order_and_replay_do_not_change_the_answer(self):
        rows = [
            {
                "plot": p,
                "date": f"2026-12-{d:02}",
                "survey_id": f"S{d}",
                "plants": n,
                "fruit_count": v,
            }
            for p, d, n, v in (
                ("A", 7, 10, 112),
                ("A", 14, 12, 128),
                ("A", 14, 12, 131),
                ("B", 7, 9, 90),
            )
        ]
        expected = compare(rows, "greenhouse_vegetables", "visible_fruit")
        self.assertEqual(
            expected[0]["reasons"], [{"code": "several_records", "field": "survey"}]
        )
        self.assertIsNone(expected[0]["reported"])
        for order in permutations(rows):
            for replay in (order, order + order):
                self.assertEqual(
                    compare(replay, "greenhouse_vegetables", "visible_fruit"), expected
                )

    def test_blanks_and_unknown_order_hold(self):
        base = definition("orchard")["example"]

        def codes(**change):
            rows = [base[0], {**base[1], **change}]
            return [
                (i["code"], i["field"]) for i in compare(rows, "orchard")[0]["reasons"]
            ]

        self.assertEqual(codes(), [])
        self.assertEqual(codes(value=""), [("value_missing", "value")])
        self.assertEqual(codes(value=float("nan")), [("value_missing", "value")])
        self.assertEqual(codes(trees=0), [("denominator_missing", "trees")])
        self.assertEqual(codes(stage=" "), [("condition_missing", "stage")])
        self.assertEqual(codes(survey=None), [("condition_missing", "survey")])
        self.assertEqual(codes(at=base[0]["at"]), [("order_unknown", "at")])
        self.assertEqual(codes(value=0), [])

    def test_errors_name_the_column(self):
        good = {
            "barn": "B",
            "start": "2026-06-01",
            "end": "2026-06-07",
            "cows": 4,
            "milk_kg": 9,
        }
        for change, words in (
            ({"milk_kg": "about 9"}, "Row 1, column 'milk_kg'"),
            ({"milk_kg": -1}, "is negative"),
            ({"milk_kg": "1,2"}, "is not a number"),
            ({"start": "6/1"}, "is not a local date"),
            ({"start": "2026-02-30"}, "is not a local date"),
            ({"barn": ""}, "is empty"),
            ({"乳量": 9}, "Choose one column for 'value'"),
        ):
            with self.subTest(words=words), self.assertRaisesRegex(TableError, words):
                compare([{**good, **change}], "dairy")
        with self.assertRaisesRegex(TableError, "Which column is 'group'"):
            compare([{"date": "2026-06-01"}], "orchard")
        with self.assertRaisesRegex(TableError, "Unknown item"):
            compare([good], "dairy", columns={"cow": "cows"})
        with self.assertRaisesRegex(ValueError, "Choose a metric"):
            compare([good], "greenhouse_vegetables")

    def test_matches_the_kernel_for_whole_counts(self):
        rng = random.Random(7)
        for _ in range(300):
            rows, observations = [], []
            for i, day in enumerate(("2026-12-07", "2026-12-14")):
                n, v = rng.randint(1, 30), rng.randint(0, 900)
                rows.append({"plot": "A", "date": day, "plants": n, "fruit_count": v})
                observations.append(
                    {
                        "ref": day,
                        "mapping": "m@1",
                        "metric": "visible_fruit@1",
                        "unit": "fruit",
                        "value": str(v),
                        "statistic": "sum",
                        "over": "plant",
                        "survey": str(i),
                        "scope": {"plot": "A", "cycle": "c"},
                        "method": "visual@1",
                        "sample": {"n": n, "complete": True},
                        "time": {"day": day, "zone": "Asia/Tokyo"},
                    }
                )
            ours = compare(rows, "greenhouse_vegetables", "visible_fruit")[0]
            theirs = kernel.evaluate(observations, "sample_mean_delta")
            self.assertEqual(ours["exact"], theirs["basis"]["exact"])

    def test_matches_direct_arithmetic_for_periods(self):
        rng = random.Random(11)
        for _ in range(300):
            start, rows, rates = date(2026, 6, 1), [], []
            for _ in range(2):
                days, area, kg = (
                    rng.randint(1, 14),
                    rng.randint(1, 400),
                    rng.randint(0, 9999),
                )
                end = start + timedelta(days=days)
                rows.append(
                    {
                        "plot": "A",
                        "start": start,
                        "end": end,
                        "area_a": area / 10,
                        "harvest_kg": kg,
                    }
                )
                rates.append(Fraction(kg * 100, area * days))
                start = end
            answer = compare(rows, "greenhouse_vegetables", "harvest")[0]
            self.assertEqual(Fraction(answer["exact"]), rates[1] - rates[0])


class Commands(unittest.TestCase):
    def test_command_reports_answers_holds_and_errors(self):
        text = (
            "date,block,trees,fruit_count\n2026-06-01,K1,3,900\n2026-06-08,K1,{},870\n"
        )
        for trees, code in (("3", 0), ("", 1), ("three", 2)):
            with tempfile.TemporaryDirectory() as folder:
                argv = [
                    "farm",
                    str(write(folder, text.format(trees))),
                    "--farm",
                    "orchard",
                ]
                out, err = io.StringIO(), io.StringIO()
                with (
                    patch("sys.argv", argv),
                    redirect_stdout(out),
                    redirect_stderr(err),
                ):
                    self.assertEqual(main(), code)
                self.assertTrue(err.getvalue() if code == 2 else out.getvalue())

    def test_kernel_mapping_error_names_the_item(self):
        mapping = {
            "id": "m@1",
            "snapshot": "s@1",
            "fields": {"value": "v", "observed.day": "d"},
        }
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "v,d\n1,2026-06-01\n")
            with self.assertRaises(kernel.InputError) as caught:
                kernel.read(path, mapping)
            self.assertEqual(caught.exception.issue["field"], "observed.day")
            with self.assertRaises(kernel.InputError) as caught:
                kernel.read(path, {**mapping, "field": {}})
            self.assertEqual(caught.exception.issue["field"], "field")


if __name__ == "__main__":
    unittest.main()
