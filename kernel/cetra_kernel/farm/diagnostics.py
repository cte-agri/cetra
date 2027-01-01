# SPDX-License-Identifier: MIT
"""Column mapping and privacy-preserving diagnostics for report tables."""

import json
from collections import Counter

from .intake import COMMON, MASS, MEAN
from .profiles import TableError
from .table import _blank, _key, _rows

ALIASES = {
    "id": ["明細ID", "記録ID", "line_id"],
    "revision": ["版", "リビジョン"],
    "day": ["業務日", "日付", "調査日", "date"],
    "group": ["対象集合", "棟", "ハウス", "区画", "house"],
    "scope": ["対象範囲"],
    "sites": ["対象拠点"],
    "value": [
        "記録値",
        "報告値",
        "測定値",
        "重量",
        "数量",
        "収穫量",
        "収穫量kg",
        "harvest_kg",
    ],
    "unit": ["単位"],
    "state": ["測定状態"],
    "duplicate_of": ["重複元"],
    "missing_reason": ["欠測理由"],
    "assertion": ["報告種別"],
    "lifecycle": ["有効状態"],
    "source_id": ["出典ID", "日誌ID"],
    "crop": ["作物ID"],
    "cycle": ["作期", "作期ID"],
    "role": ["明細種別"],
    "stage": ["工程", "測定工程"],
    "metric": ["指標", "指標ID"],
    "version": ["指標版"],
    "mode": ["入力方式"],
    "method": ["測定方法"],
    "position": ["測定位置"],
    "sample_count": ["標本数", "調査株数"],
    "disjoint": ["重複なし"],
}
HINTS = {
    "allocation_missing": "拠点の一覧と対応する版の配分量を確認",
    "joint_unallocated": "拠点別の配分を記入。集合全体を調べる場合だけ --joint を使用",
    "sample_count_missing": "平均ごとの正の標本数を確認",
    "disjoint_unconfirmed": "標本の重複有無を確認するか、調査の採否を記入",
    "work_unresolved": "同じ日誌の重量に含まれるかを確認し、別収穫なら数量を記入",
    "survey_unresolved": "再測定か別標本かを確認",
    "value_missing": "未記入、実測ゼロ、撤回、重複を仕分け",
    "direction_uncertain": "同日の調査候補または未記入の重量を確認",
    "unsupported_unit": "g、kg、t への換算根拠を確認",
    "cycle_changed": "作期の違い、記入漏れを確認",
    "stage_changed": "収穫、選別、出荷などの工程を分離",
    "definition_changed": "測定条件と指標の版を照合",
    "not_independent": "合計と内訳の二重計上を解消",
}


def _mapped(table, question, columns):
    rows = _rows(table)
    header = {k for r in rows for k in r}
    columns = {} if columns is None else columns
    if not isinstance(columns, dict) or set(columns) - set(ALIASES):
        raise TableError("Use a known field for each column mapping.")
    rename = {}
    conflicts = set()
    for name, aliases in ALIASES.items():
        keys = {_key(s) for s in [name, *aliases]}
        hits = [k for k in header if _key(k) in keys]
        if name in columns:
            chosen = columns[name]
            if chosen not in header or (name in header and name != chosen):
                conflicts.add(name)
                continue
            hits = [chosen]
        if len(hits) > 1:
            conflicts.add(name)
        elif hits:
            if hits[0] in rename:
                conflicts.update((name, rename[hits[0]]))
            rename[hits[0]] = name
    need = COMMON + (MEAN if question.endswith("mean_direction") else MASS)
    needed = set(need)
    if question == "pooled_mean_direction":
        needed.add("sample_count")
    gaps = sorted(needed - set(rename.values()) - conflicts)
    mapped = [{rename.get(k, k): v for k, v in row.items()} for row in rows]
    return mapped, gaps, sorted(conflicts)


def _daily(rows):
    return all(set(row) == {"group", "day", "value"} for row in rows) and bool(rows)


def map_reports(table, question, columns=None, *, daily_kg=False):
    rows, _gaps, conflicts = _mapped(table, question, columns)
    if conflicts:
        raise TableError("Check column mapping for " + ", ".join(conflicts))
    if daily_kg:
        if question not in ("mass_delta", "mass_direction") or not _daily(rows):
            raise TableError(
                "Daily kg requires exactly group, day and value for a mass question."
            )
        seen = set()
        for i, r in enumerate(rows, 1):
            key = json.dumps([r["group"], r["day"]], ensure_ascii=False, default=str)
            if key in seen:
                raise TableError(
                    f"Row {i}: repeated daily total. Resolve revisions and duplicates first."
                )
            seen.add(key)
            r.update(
                id="day:" + key,
                scope="single",
                unit="kg",
                role="independent",
                stage="unknown",
            )
    return rows


def diagnose_reports(table, question, *, columns=None, **options):
    """No names, dates, reference IDs, values or free-form error strings."""
    from .reports import NEXT, QUESTIONS, compare_reports, summarize_reports

    if question not in QUESTIONS:
        raise TableError("Unknown question.")
    raw = _rows(table)
    rows, gaps, conflicts = _mapped(raw, question, columns)
    diag = {
        "rows": len(rows),
        "missing_columns": gaps,
        "ambiguous_columns": conflicts,
        "blank_cells": {
            k: sum(_blank(r.get(k)) for r in rows)
            for k in sorted(ALIASES)
            if any(k in r for r in rows)
        },
        "comparisons": None,
    }
    if question in ("mass_delta", "mass_direction") and _daily(rows) and not conflicts:
        diag["daily_kg_layout"] = True
        if options.get("daily_kg"):
            diag["missing_columns"] = gaps = []
        else:
            diag["hint"] = (
                "1棟1日1行、単位kgの確定した日計であれば --daily-kg で比較できます。"
            )
    if not rows or conflicts or any(k != "sample_count" for k in gaps):
        diag["error"] = "check_columns"
        return diag
    try:
        report = compare_reports(raw, question, columns=columns, **options)
    except TableError as exc:
        # The caller may inspect the failing row locally. Never print the source value here.
        import re

        pos = re.match(r"Row (\d+):", str(exc))
        diag["error"] = "check_rows_or_options"
        if pos and int(pos[1]) > 0:
            diag["input_row"] = int(pos[1])
        return diag
    summary = summarize_reports(report)
    diag["comparisons"] = summary
    diag["current_values"] = report["current_values"]
    fixes = Counter()
    for r in report["results"]:
        if len(r["reasons"]) == 1:
            fixes.update(r["reasons"])
    diag["next"] = [
        {
            "reason": code,
            "affected_pairs": count,
            "only_blocker": fixes[code],
            "check": HINTS.get(code, NEXT[code]),
        }
        for code, count in sorted(
            summary["blockers"].items(), key=lambda item: (-item[1], item[0])
        )
    ]
    return diag
