# SPDX-License-Identifier: MIT
"""Validate a local report ledger before comparing any recorded days."""

import re
from collections import Counter, defaultdict
from datetime import date
from fractions import Fraction

from ..primitives import text
from .profiles import TableError, read_json
from .table import _blank, _number, _rows

KG = {"t": Fraction(1000), "kg": Fraction(1), "g": Fraction(1, 1000)}
COMMON = ("id", "day", "group", "scope", "value", "unit")
MEAN = ("metric", "version", "mode")
MASS = ("stage", "role")
FILTERS = {
    "lifecycle": ({"active"}, {"excluded", "voided", "superseded"}),
    "assertion": (
        {"actual_report", "observation"},
        {"planned", "advice", "hypothesis", "question", "negated"},
    ),
}


def positive(value):
    if type(value) in (str, int) and re.fullmatch("[1-9][0-9]{0,17}", str(value)):
        return int(value)
    return None


def _key(row, name, i):
    v = row.get(name)
    if not text(v):
        raise TableError(f"Row {i}: supply a nonempty string in {name!r}.")
    return v


def _latest(rows, excluded):
    """Choose revisions before lifecycle filtering. A tombstone never revives the old value."""
    versions = defaultdict(dict)
    versioned = any("revision" in r for r in rows)
    for i, r in enumerate(rows, 1):
        if any(str(k).startswith("_") for k in r):
            raise TableError(f"Row {i}: underscore fields are reserved.")
        if not versioned and "id" not in r:
            # Legacy excluded rows can omit their payload.
            yield i, r
            continue
        ident = _key(r, "id", i)
        rev = positive(r.get("revision") if versioned else 1)
        if rev is None:
            raise TableError(f"Row {i}: expected a positive integer revision.")
        if rev in versions[ident]:
            if versions[ident][rev][1] != r:
                raise TableError(f"Row {i}: conflicting data for one id and revision.")
            excluded["replay"] += 1
        else:
            versions[ident][rev] = (i, r)
    for ident in sorted(versions):
        revs = versions[ident]
        if len(revs) > 1:
            excluded["older_revision"] += len(revs) - 1
        rev = max(revs)
        i, row = revs[rev]
        yield i, dict(row, _ref=f"{ident}@{rev}")


def _current(rows, mean, excluded):
    fields = COMMON + (MEAN if mean else MASS)
    present = [name for name in FILTERS if any(name in row for row in rows)]
    for i, r in _latest(rows, excluded):
        skip = None
        for name in present:
            include, omit = FILTERS[name]
            v = _key(r, name, i)
            if v in omit:
                skip = skip or name
            elif v not in include:
                raise TableError(f"Row {i}: unsupported {name}.")
        if skip:
            excluded[skip] += 1
            continue
        missing = [name for name in fields if name not in r]
        if missing:
            raise TableError(f"Row {i}: missing columns {missing}.")
        day = _key(r, "day", i)
        try:
            if date.fromisoformat(day).isoformat() != day:
                raise ValueError
        except ValueError:
            raise TableError(f"Row {i}: day must be YYYY-MM-DD.") from None
        _key(r, "group", i)
        if mean:
            _key(r, "metric", i)
        if _key(r, "scope", i) not in ("single", "joint"):
            raise TableError(f"Row {i}: declare scope as single or joint.")
        if not mean:
            for k in ("source_id", "crop", "cycle"):
                if not _blank(r.get(k)) and not text(r[k]):
                    raise TableError(f"Row {i}: check {k}.")
            if r["role"] == "work" and not (_blank(r["value"]) and _blank(r["unit"])):
                raise TableError(f"Row {i}: work cannot contain a weight or unit.")
        if not _blank(r.get("state")):
            state = r["state"]
            if state not in ("measured", "zero", "missing") or (
                state == "missing"
            ) != _blank(r["value"]):
                raise TableError(f"Row {i}: state does not match value.")
            if state == "zero" and _number(r["value"], "value", i) != 0:
                raise TableError(f"Row {i}: explicit zero requires value 0.")
        if not _blank(r.get("missing_reason")) and not _blank(r["value"]):
            raise TableError(f"Row {i}: clear missing_reason for a measured value.")
        yield r


def _unique(current, excluded):
    by_ref = {r["_ref"]: r for r in current}
    for r in current:
        target = r.get("duplicate_of")
        if _blank(target):
            yield r
            continue
        original = by_ref.get(target) if text(target) else None
        if not original or not _blank(original.get("duplicate_of")):
            raise TableError("Duplicate must reference a current original id@revision.")

        def facts(row):
            return {
                k: v
                for k, v in row.items()
                if k not in {"id", "revision", "duplicate_of", "_ref", "_duplicates"}
                and not _blank(v)
            }

        if facts(original) != facts(r):
            raise TableError(
                "Duplicate and original differ. Resolve the correction first."
            )
        excluded["duplicate"] += 1
        original.setdefault("_duplicates", []).append(r["_ref"])


def _roster(r):
    raw = r.get("sites")
    if _blank(raw):
        return ()
    sites = raw.split("|") if text(raw) else []
    if len(sites) < 2 or not all(map(text, sites)) or len(set(sites)) != len(sites):
        raise TableError(
            "sites must list at least two distinct targets separated by |."
        )
    return tuple(sorted(sites))


def _mass(r):
    unit = r.get("unit")
    if not text(unit) or unit not in KG or _blank(r.get("value")):
        raise TableError("Allocation needs a measured mass in g, kg or t.")
    v = _number(r["value"], "value", 0)
    if v < 0:
        raise TableError("Negative allocation.")
    return v * KG[unit]


def _allocations(table):
    portions = defaultdict(dict)
    for i, r in enumerate(_rows(table) if table is not None else [], 1):
        ref = _key(r, "ref", i)
        target = _key(r, "site", i)
        if target in portions[ref]:
            raise TableError(f"Row {i}: duplicated allocation for the same site.")
        _mass(r)
        portions[ref][target] = {k: r[k] for k in ("ref", "site", "unit", "value")}
    return portions


def _scope(rows, site, allocations, excluded):
    portions = _allocations(allocations)
    groups = {}
    for row in rows:
        key = row["group"]
        if row["scope"] == "single":
            if not _blank(row.get("sites")):
                raise TableError("Only joint rows accept a site list.")
            if site is None or key == site:
                yield row
            else:
                excluded["other_site"] += 1
            continue
        targets = _roster(row)
        if groups.setdefault(key, targets) != targets:
            raise TableError("Joint membership changed. Separate the series.")
        if site is None:
            yield row
            continue
        parts = portions.pop(row["_ref"], {})
        if parts:
            if set(parts) != set(targets):
                raise TableError(
                    "Supply exactly one allocation per target, including explicit zeros."
                )
            if row["role"] != "independent" or sum(map(_mass, parts.values())) != _mass(
                row
            ):
                raise TableError(
                    "Allocated masses must reconcile with one independent measured total."
                )
        if targets and site not in targets:
            excluded["other_site"] += 1
            continue
        projected = dict(row, group=site, scope="single", _source_group=key)
        if not parts:
            # Preserve the day even if attribution is impossible. A lower bound
            # on a joint mass is never a lower bound on a member's mass.
            projected.update(value=None, unit="", _unallocated=True)
        else:
            part = parts[site]
            projected.update(value=part["value"], unit=part["unit"], _allocation=parts)
        yield projected
    if portions:
        raise TableError("Allocation reference is stale, inactive or not a joint line.")


def _select(groups, selections, excluded):
    decisions = read_json(selections)
    if not isinstance(decisions, list):
        raise TableError("Expected a list of decisions.")
    index = {
        r["_ref"]: (days, d)
        for days in groups.values()
        for d, lines in days.items()
        for r in lines
    }
    for item in decisions:
        if not isinstance(item, dict) or set(item) != {
            "accepted",
            "rejected",
            "reviewer",
            "reason",
        }:
            raise TableError(
                "Each choice needs accepted, rejected, reviewer and reason."
            )
        accept = item["accepted"]
        reject = item["rejected"]
        if (
            not text(accept)
            or accept not in index
            or not isinstance(reject, list)
            or not reject
            or not all(map(text, reject))
            or len(set(reject)) != len(reject)
            or accept in reject
            or not text(item["reviewer"])
            or not text(item["reason"])
        ):
            raise TableError("Invalid or stale survey choice.")
        days, d = index[accept]
        lines = days[d]
        if {r["_ref"] for r in lines} != {accept, *reject}:
            raise TableError(
                "Review all current candidates of this group, day and metric."
            )
        if any(
            any(r.get(k) != lines[0].get(k) for r in lines)
            for k in ("scope", "version", "unit", "method", "position", "mode")
        ):
            raise TableError("A choice cannot merge different definitions.")
        selected = next(r for r in lines if r["_ref"] == accept)
        days[d] = [
            dict(
                selected,
                _choice=dict(item, rejected=sorted(reject)),
                _alternatives=[r for r in lines if r["_ref"] != accept],
            )
        ]
        excluded["rejected"] += len(reject)


def prepare(table, mean, *, site=None, allocations=None, selections=None):
    rows = _rows(table)
    if not rows:
        raise TableError("The table has no rows.")
    if (site is not None and (not text(site) or mean)) or (
        allocations is not None and site is None
    ):
        raise TableError("Site allocation needs a mass question and one target site.")
    if not mean and selections is not None:
        raise TableError("Survey choices apply only to reported means.")
    excluded = Counter()
    active = list(_current(rows, mean, excluded))
    linked = (
        allocations is not None
        or selections is not None
        or any(not _blank(r.get("duplicate_of")) for r in active)
    )
    if linked and any("revision" not in r for r in active):
        raise TableError("Supply explicit revisions when referencing another line.")
    unique = list(_unique(active, excluded))
    states = Counter()
    for r in unique:
        if _blank(r["value"]):
            states["missing"] += 1
        else:
            try:
                number = _number(r["value"], "value", 0)
                states[
                    "invalid"
                    if not mean and number < 0
                    else "zero"
                    if number == 0
                    else "measured"
                ] += 1
            except TableError:
                states["invalid"] += 1
    groups = defaultdict(lambda: defaultdict(list))
    for r in _scope(unique, site, allocations, excluded):
        groups[r["group"], r["metric"] if mean else "mass"][r["day"]].append(r)
    if selections is not None:
        _select(groups, selections, excluded)
    return (
        groups,
        dict(sorted(excluded.items())),
        {k: states[k] for k in ("measured", "zero", "missing", "invalid")},
    )
