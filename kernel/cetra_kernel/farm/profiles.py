# SPDX-License-Identifier: MIT
"""Declarative, local additions to a farming type. No executable expressions."""

import json
import unicodedata
from copy import deepcopy
from pathlib import Path

from ..catalog import identifier, versioned
from ..primitives import Stop, decimal, text
from .types import definition


class TableError(ValueError):
    """The table or its configuration cannot be interpreted safely."""


def no_duplicates(pairs):
    data = {}
    for name, value in pairs:
        if name in data:
            raise TableError("Duplicate JSON key.")
        data[name] = value
    return data


def read_json(source):
    if isinstance(source, (str, Path)):
        return json.loads(
            Path(source).read_text(encoding="utf-8-sig"),
            object_pairs_hook=no_duplicates,
        )
    return deepcopy(source)


def probability(value):
    try:
        if isinstance(value, float):
            value = str(value)
        x = decimal(value)
    except Stop:
        raise TableError("Expected a decimal confidence between 0 and 1.") from None
    if not 0 <= x <= 1:
        raise TableError("Expected a decimal confidence between 0 and 1.")
    return x


TRACK = {
    "members": ["member_ids", "個体ID一覧"],
    "identity": ["identity", "ID範囲"],
    "tracker": ["tracker", "追跡手法版"],
    "confidence": ["confidence", "対応信頼度"],
}


CAMERA = "greenhouse_camera@1"
CAMERAS = {
    CAMERA: ("greenhouse_vegetables", "visible_fruit"),
    "orchard_camera@1": ("orchard", "fruit_on_tree"),
}
MANUAL_METHODS = {"visual", "manual", "目視", "手計数", "手数え"}
IMAGE_METHODS = {
    "camera",
    "カメラ",
    "画像",
    "画像解析",
    "カメラ計測",
    "aiカメラ",
    "ドローン",
}


def method_key(name):
    return unicodedata.normalize("NFKC", name).strip().casefold()


def read_profile(source):
    """The packaged policy fixes comparison requirements, not the user's column names."""
    if source is None:
        return None
    standard = isinstance(source, str) and source in CAMERAS
    cfg = None if standard else read_json(source)
    name = source if standard else cfg.get("id") if isinstance(cfg, dict) else None
    if isinstance(name, str) and name in CAMERAS:
        farm, metric = CAMERAS[name]
        policy = {
            "id": name,
            "farm": farm,
            "metric": metric,
            "strict": True,
            "same": ["view", "detector"],
            "tracking": {"min_confidence": "0.95"},
        }
        if standard:
            return policy
        if any(cfg.get(k) != v for k, v in policy.items()):
            raise TableError(
                "Use a distinct profile ID when changing a built-in camera policy."
            )
    return cfg


def method_issue(rule, rows):
    """A registered manual method needs no camera evidence. Unknown labels never pass silently."""
    if not rule.get("survey"):
        return None
    methods = {method_key(r["method"]) for r in rows if r.get("method")}
    if not methods or methods <= MANUAL_METHODS:
        return None
    if methods - MANUAL_METHODS - IMAGE_METHODS:
        return "method_unregistered"
    if (
        not {"view", "detector"}.issubset(rule["extra_same"])
        or "min_confidence" not in rule
    ):
        return "camera_profile_required"
    return None


def camera_checks(rule, rows, evaluated, context):
    """Report only checks actually run. A check may still have failed."""
    if not rule.get("survey"):
        return {}
    methods = {method_key(r["method"]) for r in rows if r.get("method")}
    if "min_confidence" not in rule and not (methods & IMAGE_METHODS):
        return {"conditions_checked": [], "conditions_unchecked": []}
    checks = {
        "camera_view": "view" in rule["extra_same"]
        and all(r.get("view") for r in rows),
        "detector_version": "detector" in rule["extra_same"]
        and all(r.get("detector") for r in rows),
        "plant_identity": "tracking" in context,
        "tracking_confidence": "tracking" in context,
        "camera_calibration": False,
        "occlusion_rate": False,
    }
    checked = [k for k, ran in checks.items() if evaluated and ran]
    coverage = {
        "conditions_checked": checked,
        "conditions_unchecked": [k for k in checks if k not in checked],
    }
    return coverage


def configure(farm, metric, profile=None, columns=None, period_end=None, strict=False):
    """Resolve one profile per call. A profile may add constraints but not remove them."""
    rule = definition(farm, metric)
    cfg = {} if profile is None else read_profile(profile)
    allowed = {
        "id",
        "farm",
        "metric",
        "columns",
        "same",
        "period_end",
        "strict",
        "tracking",
    }
    if not isinstance(cfg, dict) or set(cfg) - allowed:
        raise TableError("Unknown profile setting or invalid profile object.")
    if profile is not None:
        if not versioned(cfg.get("id")) or (cfg.get("farm"), cfg.get("metric")) != (
            farm,
            rule["metric"],
        ):
            raise TableError(
                "Profile requires id@version and matching farm and metric."
            )
    if type(cfg.get("strict", False)) is not bool or type(strict) is not bool:
        raise TableError("strict must be a boolean.")
    if period_end is not None and cfg.get("period_end", period_end) != period_end:
        raise TableError("period_end conflicts with the profile.")
    end = cfg.get("period_end", period_end)
    if end not in (None, "exclusive", "inclusive") or (end and not rule.get("period")):
        raise TableError(
            "Use period_end='inclusive' or 'exclusive' for period totals only."
        )
    if not rule.get("period"):
        rule["names"]["time_precision"] = ["time_precision", "時刻精度"]
    additions = cfg.get("same", [])
    reserved = {
        "when",
        "at",
        "end",
        "start",
        "sample",
        "group",
        "value",
        "survey",
        "exposure",
        "profile",
        "row",
        "time",
        "missing",
        *TRACK,
    }
    if (
        not isinstance(additions, list)
        or not all(identifier(s) for s in additions)
        or len(set(additions)) != len(additions)
    ):
        raise TableError("same must be a list of unique field identifiers.")
    for name in additions:
        if name in reserved or name in rule["names"]:
            raise TableError(f"Cannot override field {name!r}.")
        rule["names"][name] = [name]
        rule["same"][name] = ["protocol_a", "protocol_b"]
        for r in rule["example"]:
            r[name] = "protocol_a"
    rule["extra_same"] = additions
    if "tracking" in cfg:
        tracking = cfg["tracking"]
        if (
            not rule.get("survey")
            or not isinstance(tracking, dict)
            or set(tracking) != {"min_confidence"}
        ):
            raise TableError("tracking requires min_confidence and a survey metric.")
        rule["min_confidence"] = probability(tracking["min_confidence"])
        rule["names"].update(TRACK)
        for r in rule["example"]:
            n = r[rule["per"][0]["column"]]
            r.update(
                identity="stable",
                members="|".join(f"P{i}" for i in range(n)),
                tracker="matching@1",
                confidence="1",
            )
    if cfg.get("id") in CAMERAS:
        # Accept both canonical field names and the packaged Japanese example.
        for field, alias in {
            "group": "栽培区",
            "value": "検出数",
            "view": "撮影面",
            "detector": "検出版",
        }.items():
            rule["names"][field].append(alias)
    mapping = {}
    for part in (cfg.get("columns", {}), columns if columns is not None else {}):
        if not isinstance(part, dict):
            raise TableError("columns must map items to headers.")
        for key, value in part.items():
            if key not in rule["names"]:
                raise TableError(f"Unknown item {key!r}. Use {sorted(rule['names'])}.")
            if not text(value) or mapping.get(key, value) != value:
                raise TableError(f"Invalid or conflicting column for {key!r}.")
            mapping[key] = value
    if len(set(mapping.values())) != len(mapping):
        raise TableError("Each input column must map to only one item.")
    rule.update(
        profile_id=cfg.get("id"),
        columns=mapping,
        strict=strict or cfg.get("strict", False),
        period_end=end,
    )
    return rule


def member_ids(value):
    ids = value.split("|") if isinstance(value, str) else value
    if (
        not isinstance(ids, (list, tuple))
        or not ids
        or not all(map(text, ids))
        or len(set(ids)) != len(ids)
    ):
        raise TableError("Expected distinct text IDs separated by |.")
    return tuple(sorted(ids))


def tracking_issues(rule, before, after, context):
    if "min_confidence" not in rule:
        return []
    rows = (before, after)
    issues = []
    for field in TRACK:
        if any(r.get(field) is None for r in rows):
            issues.append({"field": field, "code": "tracking_missing"})
    if issues:
        return issues
    threshold = rule["min_confidence"]
    smallest = min(r["confidence"] for r in rows)
    context["tracking"] = {
        "minimum": str(threshold),
        "lowest": str(smallest),
        "trackers": [r["tracker"] for r in rows],
    }
    if any(r["identity"] != "stable" for r in rows):
        issues.append({"field": "identity", "code": "identity_not_stable"})
    if (
        any(not versioned(r["tracker"]) for r in rows)
        or before["tracker"] != after["tracker"]
    ):
        issues.append({"field": "tracker", "code": "tracker_unverified"})
    if smallest < threshold:
        issues.append({"field": "confidence", "code": "low_confidence"})
    item = rule["per"][0]["column"]
    if any(len(r["members"]) != r.get(item) for r in rows):
        issues.append({"field": "members", "code": "member_count_mismatch"})
    if before["members"] != after["members"]:
        issues.append({"field": "members", "code": "members_changed"})
    if not issues:
        context["tracking"]["matched_count"] = len(before["members"])
    return issues
