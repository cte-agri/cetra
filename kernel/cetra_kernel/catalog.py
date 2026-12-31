"""Validate data-only metric profiles. Never infer additivity from a unit."""

import json
import re
from importlib.resources import files

from .primitives import INVALID, Stop, decimal, need, text

_DEFINITIONS = json.loads(
    files(__package__).joinpath("metrics.json").read_text(encoding="utf-8")
)
_KEYS = {
    "metric",
    "kind",
    "unit",
    "entity",
    "requires",
    "limits",
    "period_total",
    "nonnegative",
    "conversions",
}


def identifier(s):
    return text(s) and re.fullmatch(r"[a-z][a-z0-9_]*", s) is not None


def versioned(s):
    return text(s) and bool(re.fullmatch(r"[^@]+@[^@]+", s))


def catalog(profiles=None):
    """Construct a fresh per-request catalog. Extensions cannot change existing rules."""
    if profiles is None:
        profiles = []
    need(isinstance(profiles, list), "invalid_profiles", "profiles")
    result = {}
    for p in [*_DEFINITIONS, *profiles]:
        need(isinstance(p, dict) and not set(p) - _KEYS, "invalid_profile", "profiles")
        name = p.get("metric")
        need(versioned(name), "invalid_profile", "profiles.metric")
        need(name not in result, "duplicate_profile", "profiles.metric")
        kind = p.get("kind")
        need(
            kind in ("count", "amount", "measurement"),
            "invalid_profile",
            "profiles.kind",
        )
        need(
            text(p.get("unit")) and identifier(p.get("entity")),
            "invalid_profile",
            "profiles",
        )
        need(
            p["entity"] != "time" or kind == "measurement",
            "invalid_profile",
            "profiles.entity",
        )
        for key in ("requires", "limits"):
            values = p.get(key, [])
            need(
                isinstance(values, list)
                and all(map(identifier, values))
                and len(set(values)) == len(values),
                "invalid_profile",
                "profiles." + key,
            )
        need(p.get("requires"), "invalid_profile", "profiles.requires")
        need(
            type(p.get("period_total", False)) is bool
            and (not p.get("period_total") or kind in ("count", "amount")),
            "invalid_profile",
            "profiles.period_total",
        )
        nn = p.get("nonnegative", kind != "measurement")
        need(
            type(nn) is bool and (nn or kind == "measurement"),
            "invalid_profile",
            "profiles.nonnegative",
        )
        factors = p.get("conversions", {})
        need(
            isinstance(factors, dict)
            and p["unit"] not in factors
            and (kind != "count" or not factors),
            "invalid_profile",
            "profiles.conversions",
        )
        for unit, factor in factors.items():
            try:
                need(
                    text(unit) and isinstance(factor, str) and decimal(factor) > 0,
                    "invalid_profile",
                    "profiles.conversions",
                )
            except Stop:
                raise Stop(INVALID, "invalid_profile", "profiles.conversions") from None
        result[name] = dict(
            p,
            nonnegative=nn,
            requires=sorted(p["requires"]),
            limits=sorted(p.get("limits", [])),
            conversions=dict(factors),
        )
    return result


def conversion(profile, unit):
    if unit == profile["unit"]:
        return decimal("1")
    factors = profile["conversions"]
    need(unit in factors, "metric_unit_conflict", "unit")
    return decimal(factors[unit])
