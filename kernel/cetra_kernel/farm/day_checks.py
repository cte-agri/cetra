# SPDX-License-Identifier: MIT
"""Reconcile missing harvest quantities against an independently verified day total."""

import hashlib
import json
import os
import re
from collections import Counter
from datetime import date
from fractions import Fraction
from pathlib import Path

from ..primitives import text
from .intake import KG, _mass
from .profiles import TableError, read_json
from .resolutions import _signed
from .table import _blank

SCHEMA = "cetra.harvest-day/2"
LEGACY = "cetra.harvest-day/1"


def _decimal(n):
    # Values are finite base-ten decimals scaled by kg units only.
    whole, remainder = divmod(n.numerator, n.denominator)
    out = str(whole)
    if remainder:
        out += "."
    while remainder:
        digit, remainder = divmod(remainder * 10, n.denominator)
        out += str(digit)
    return out


def _entry(group, day, lines, joint):
    if not any(_blank(r["value"]) for r in lines):
        return None
    if (
        len({r["scope"] for r in lines}) != 1
        or (lines[0]["scope"] == "joint" and not joint)
        or len(
            {
                r["stage"] if not _blank(r["stage"]) else "unknown"
                for r in lines
                if _blank(r["stage"]) or text(r["stage"])
            }
        )
        > 1
        or len({r["crop"] for r in lines if text(r.get("crop"))}) > 1
    ):
        return None
    known = Fraction()
    view = []
    for r in lines:
        unit = r["unit"]
        if not _blank(r["stage"]) and not text(r["stage"]):
            return None
        missing = _blank(r["value"])
        if not _blank(unit) and (not text(unit) or unit not in KG):
            return None
        if r["role"] != "independent" and not (
            missing and _blank(unit) and r["role"] in ("unreported", "work")
        ):
            return None
        if not missing:
            try:
                known += _mass(r)
            except TableError:
                return None
        view.append(
            {
                "ref": r["_ref"],
                "role": r["role"],
                "unit": unit if text(unit) else "",
                "value": None if missing else str(r["value"]),
                "source": r.get("source_id") if text(r.get("source_id")) else None,
            }
        )
    if any("revision" not in r for r in lines):
        raise TableError("Daily checks require explicit revisions for all source rows.")
    payload = json.dumps(lines, sort_keys=True, default=str, separators=(",", ":"))
    return {
        "group": group,
        "day": day,
        "snapshot": hashlib.sha256(payload.encode()).hexdigest(),
        "subtotal": _decimal(known),
        "stage": lines[0]["stage"] if text(lines[0]["stage"]) else "unknown",
        "scope": lines[0]["scope"],
        "sites": lines[0].get("sites") or "",
        "lines": view,
    }


def _entries(groups, joint):
    entries = {}
    for (group, _), days in sorted(groups.items()):
        for day, lines in sorted(days.items()):
            entry = _entry(group, day, lines, joint)
            if entry is not None:
                entries[group, day] = entry
    return entries


def scale_warning(a, b):
    """A warning only. Zero weights and unresolved edges have separate rules."""
    return min(a, b) > 0 and max(a, b) >= 5 * min(a, b)


def _validate_ack(ack, kg, entry):
    """Check what was confirmed at entry. Recompute current warnings separately."""
    error = TableError("Invalid warning acknowledgment.")
    if not isinstance(ack, dict) or ack.get("kg") != kg:
        raise error
    if ack == {"code": "recheck_zero_work", "kg": kg}:
        if Fraction(kg) or not any(r["role"] == "work" for r in entry["lines"]):
            raise error
        return
    if (
        set(ack) != {"kg", "code", "reference", "reference_kg"}
        or ack["code"] != "recheck_total_scale"
    ):
        raise error
    ref, amount = ack["reference"], ack["reference_kg"]
    if not text(amount) or not re.fullmatch(r"[0-9]{1,64}(?:\.[0-9]{1,64})?", amount):
        raise error
    if ref == "subtotal":
        if amount != entry["subtotal"]:
            raise error
    else:
        if not text(ref) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", ref):
            raise error
        try:
            elapsed = (date.fromisoformat(ref) - date.fromisoformat(entry["day"])).days
        except ValueError:
            raise error from None
        if abs(elapsed) != 1:
            raise error
    if not scale_warning(Fraction(kg), Fraction(amount)):
        raise error


def apply_days(groups, joint, checks):
    sheet = read_json(checks)
    if (
        not isinstance(sheet, dict)
        or set(sheet) != {"schema", "joint", "tasks"}
        or sheet["schema"] not in (SCHEMA, LEGACY)
        or sheet["joint"] is not joint
        or not isinstance(sheet["tasks"], list)
    ):
        raise TableError("Use a matching harvest day sheet.")
    current = _entries(groups, joint)
    for task in sheet["tasks"]:
        if (
            not isinstance(task, dict)
            or not text(task.get("group"))
            or not text(task.get("day"))
        ):
            raise TableError("Invalid daily reference.")
        group, day = task["group"], task["day"]
        entry = current.pop((group, day), None)
        if entry is None or task != {**entry, "decision": task.get("decision")}:
            raise TableError("Duplicate or stale daily evidence. Regenerate the sheet.")
        decision = task["decision"]
        if decision is None:
            continue
        if not isinstance(decision, dict) or decision.get("kind") not in (
            "total",
            "unknown",
        ):
            raise TableError("Choose total or unknown.")
        verified = decision["kind"] == "total"
        fields = {"kg", "proof_ref"} if verified else set()
        if verified and sheet["schema"] == SCHEMA and "warning_ack" in decision:
            fields.add("warning_ack")
        _signed(decision, fields)
        if verified:
            kg = decision["kg"]
            if (
                not text(decision["proof_ref"])
                or not text(kg)
                or not re.fullmatch(r"[0-9]{1,18}(?:\.[0-9]{1,12})?", kg)
                or Fraction(kg) < Fraction(entry["subtotal"])
            ):
                raise TableError(
                    "Supply a source reference and total kg at least as large as the recorded subtotal."
                )
            if "warning_ack" in decision:
                _validate_ack(decision["warning_ack"], kg, entry)
        # Keep all original lines, including missing ones, in the case identity.
        lines = groups[group, "mass"][day]
        lines[0]["_day_check"] = {
            "day": day,
            "snapshot": task["snapshot"],
            "subtotal": task["subtotal"],
            "decision": decision,
        }


def _best(tasks, edges, budget, spans):
    """Exact maximum gain for a fixed budget on disjoint paths of adjacent report days."""
    # One extra answer outweighs the entire span penalty across all edges.
    base = 1 + sum(spans)
    singles = Counter()
    links = {}
    for e, days in zip(edges, spans):
        if len(e) == 1:
            singles[e[0]] += base - days
        else:
            links[tuple(e)] = base - days
    states = {(0, False): (0, ())}
    previous = None
    for index, key in enumerate(tasks):
        following = {}
        for (used, last), (gain, picks) in states.items():
            for take in (False, True):
                cost = used + take
                if cost > budget:
                    continue
                added = (
                    singles[key] + (links.get((previous, key), 0) if last else 0)
                    if take
                    else 0
                )
                candidate = (gain + added, picks + (index,) if take else picks)
                old = following.get((cost, take))
                if (
                    old is None
                    or candidate[0] > old[0]
                    or (candidate[0] == old[0] and candidate[1] < old[1])
                ):
                    following[cost, take] = candidate
        states = following
        previous = key
    _, chosen = min(states.values(), key=lambda x: (-x[0], len(x[1]), x[1]))
    selected = {tasks[i] for i in chosen}
    # First ask about a day that can yield an answer immediately, when possible.
    priority = sorted(chosen, key=lambda i: not singles[tasks[i]])
    return sum(selected.issuperset(e) for e in edges), priority


def day_plan(groups, joint, results, budget, day_review=None, *, edge_days=None):
    """Count each newly answerable pair exactly once, keeping the original calendar."""
    if type(budget) is not int or not 1 <= budget <= 100:
        raise TableError("Select a review budget of 1 to 100 days.")
    entries = _entries(groups, joint)
    edges = []
    spans = []
    blocked = Counter()
    for result in results:
        if result["status"] == "answered":
            continue
        group = result["group"]
        keys = [(group, d) for d in (result["from"], result["to"])]
        required = [
            k
            for k in keys
            if any(_blank(r["value"]) for r in groups[group, "mass"][k[1]])
        ]
        blockers = set(result["reasons"]) - {"value_missing", "work_unresolved"}
        if any(k not in entries for k in required):
            blockers.add("ineligible_day")
        if blockers or not required:
            blocked["+".join(sorted(blockers)) or "other"] += 1
            continue
        edges.append(required)
        spans.append(result["elapsed_days"])
    if edge_days is not None:
        edge_days.extend(spans)
    used = {k for edge in edges for k in edge}
    keys = [k for k in entries if k in used]
    decisions = {}
    if day_review is not None:
        # Validate revisions, units, subtotal, signature and scope before counting attempts.
        apply_days(groups, joint, day_review)
        for key in entries:
            group, day = key
            checked = groups[group, "mass"][day][0].get("_day_check")
            if checked:
                if key not in used:
                    raise TableError("Review includes a day outside this plan.")
                decisions[key] = checked["decision"]
    unavailable = {key for key, d in decisions.items() if d["kind"] == "unknown"}
    remaining = max(0, budget - len(decisions))
    pending = []
    pending_spans = []
    gained = 0
    for edge, days in zip(edges, spans):
        if unavailable.intersection(edge):
            blocked["day_unconfirmed"] += 1
        else:
            need = [key for key in edge if key not in decisions]
            if need:
                pending.append(need)
                pending_spans.append(days)
            else:
                gained += 1
    gain, picks = _best(keys, pending, remaining, pending_spans)
    selected = set(picks)
    ordered = [keys[i] for i in picks] + [
        k for i, k in enumerate(keys) if i not in selected
    ]
    positions = {k: i for i, k in enumerate(ordered)}
    sheet = {
        "schema": SCHEMA,
        "joint": joint,
        "tasks": [dict(entries[k], decision=decisions.get(k)) for k in ordered],
    }
    initial = sum(r["status"] == "answered" for r in results)
    stats = {
        "pairs": len(results),
        "answers_initial": initial,
        "answers_now": initial + gained,
        "attempted_days": len(decisions),
        "unavailable_days": len(unavailable),
        "remaining_budget": remaining,
        "days": len(ordered),
        "budget": budget,
        "recommended_days": len(picks),
        "additional_with_budget": gain,
        "additional_if_all": len(pending),
        "require_two_days": sum(len(e) == 2 for e in pending),
        "unresolved": dict(sorted(blocked.items())),
    }
    return sheet, stats, [[positions[k] for k in edge] for edge in edges]


def write_field_page(path, sheet, stats, edges, *, context=None, edge_days=None):
    # Only insert JSON with HTML delimiters escaped. Input labels are never markup.
    tasks = sheet["tasks"]
    order = sorted(
        range(len(tasks)), key=lambda i: (tasks[i]["group"], tasks[i]["day"])
    )
    payload = json.dumps(
        {
            "sheet": sheet,
            "stats": stats,
            "edges": edges,
            "order": order,
            "context": context,
            "spans": edge_days or [1] * len(edges),
        },
        ensure_ascii=True,
        allow_nan=False,
    )
    template = Path(__file__).with_name("field.html").read_text(encoding="utf8")
    html = template.replace(
        "__CETRA_RECORDS__",
        payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"),
    )
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
        "w",
        encoding="utf-8",
    ) as stream:
        stream.write(html)
