# SPDX-License-Identifier: MIT
"""Exact arithmetic and temporal primitives for the observation contract."""

import re
from datetime import date, datetime, timezone
from fractions import Fraction
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

RULES = "cetra.kernel/0.1.0-dev.3"
QUESTIONS = (
    "reported_delta",
    "sample_mean_delta",
    "sample_rate_delta",
    "baseline_total_delta",
    "common_total_delta",
    "time_mean",
    "measurement_mean_delta",
    "baseline_direction",
)
INVALID, SELECT, REVIEW, MISSING = (
    "invalid_input",
    "selection_required",
    "review_required",
    "insufficient_data",
)


def text(value):
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and value.isprintable()
    )


class Stop(Exception):
    def __init__(self, status, reason, field, refs=()):
        self.issue = {
            "status": status,
            "reason": reason,
            "field": field,
            "refs": list(refs),
        }


def need(condition, reason, field, status=INVALID):
    if not condition:
        raise Stop(status, reason, field)


def decimal(value):
    if type(value) is int:
        need(abs(value) < 10**24, "invalid_number", "value")
    s = str(value) if type(value) is int else value
    need(
        isinstance(s, str) and re.fullmatch(r"-?[0-9]{1,24}(?:\.[0-9]{1,18})?", s),
        "invalid_number",
        "value",
    )
    return Fraction(s)


def show(v, precision=2):
    """Half up at the display boundary only. Preserve exact numerator/denominator."""
    scale = 10**precision
    mag = (abs(v.numerator) * scale * 2 + v.denominator) // (2 * v.denominator)
    sign = "-" if v < 0 and mag else ""
    digits = f"{mag // scale}.{mag % scale:0{precision}d}"
    return sign + digits.rstrip("0").rstrip(".")


def instant(value):
    need(
        text(value)
        and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
            value,
        )
        and not value.endswith("-00:00"),
        "invalid_timestamp",
        "time",
    )
    try:
        # Python 3.9 requires exactly 3 or 6 fractional digits.
        padded = re.sub(
            r"\.([0-9]{1,6})", lambda m: "." + m.group(1).ljust(6, "0"), value
        )
        return datetime.fromisoformat(padded.replace("Z", "+00:00")).astimezone(
            timezone.utc
        )
    except (ValueError, OverflowError):
        raise Stop(INVALID, "invalid_timestamp", "time") from None


def period(t):
    need(isinstance(t, dict), "invalid_time", "time")
    if not t:
        return None
    if set(t) == {"start", "end"}:
        start, end = instant(t["start"]), instant(t["end"])
        need(start < end, "invalid_interval", "time")
        return ("interval", start, end)
    if set(t) == {"at"}:
        return ("instant", instant(t["at"]))
    need(set(t) <= {"day", "zone"} and text(t.get("day")), "invalid_time", "time")
    try:
        day = date.fromisoformat(t["day"])
        need(day.isoformat() == t["day"], "invalid_day", "time.day")
        if "zone" in t:
            need(text(t["zone"]), "invalid_zone", "time.zone")
            ZoneInfo(t["zone"])
    except (ValueError, ZoneInfoNotFoundError):
        raise Stop(INVALID, "invalid_local_day", "time") from None
    return ("day", day, t.get("zone"))


def mean(values):
    return sum(values, Fraction()) / len(values)


def elapsed_days(delta):
    """One elapsed day is exactly 86,400 seconds. No binary floating point."""
    return Fraction(micros(delta), 86400 * 1000000)


def rate(total, population, days):
    """Average per sampled unit per elapsed day, normalized before subtraction."""
    return Fraction(total) / population / days


def micros(delta):
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds
