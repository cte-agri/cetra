# SPDX-License-Identifier: MIT
"""Local-only adapters. Mapping files are data, never evaluated as code."""

import csv
import json
import re
from decimal import Decimal
from pathlib import Path

from .catalog import identifier
from .primitives import text


class InputError(ValueError):
    def __init__(self, code, *, row=None, field=None):
        super().__init__(code)
        self.issue = {"status": "invalid_input", "reason": code, "value": None}
        if row is not None:
            self.issue["row"] = row
        if field:
            self.issue["field"] = field


def _object(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise InputError("duplicate_key")
        result[k] = v
    return result


def _bad_number(_):
    raise InputError("invalid_number")


def decode(text, *, mapped=False):
    try:
        return json.loads(
            text,
            parse_float=Decimal if mapped else _bad_number,
            object_pairs_hook=_object,
            parse_constant=_bad_number,
        )
    except (ValueError, RecursionError, ArithmeticError) as e:
        if isinstance(e, InputError):
            raise
        raise InputError("invalid_json") from None


# Only explicit destinations can reach the kernel.
TARGETS = {
    "ref",
    "survey",
    "method",
    "metric",
    "value",
    "unit",
    "statistic",
    "over",
    "part_of",
    "missing_reason",
    "time.day",
    "time.zone",
    "time.start",
    "time.end",
    "time.at",
    "scope.plot",
    "scope.cycle",
    "scope.point",
    "scope.crop",
    "sample.identity",
    "sample.n",
    "sample.complete",
    "sample.members",
    "sample.design",
    "sample.values",
}


def _extract(row, path, literal, number):
    for key in [path] if literal else path.split("."):
        if not isinstance(row, dict) or key not in row:
            raise InputError("unmapped_column", row=number, field=path)
        row = row[key]
    return row


def _quantity(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, list):
        return [_quantity(v) for v in value]
    return value


def _convert(value, field):
    if field in ("sample.members", "sample.values") and isinstance(value, str):
        value = decode(value, mapped=True)
    if field == "sample.values" and isinstance(value, dict):
        return {k: _quantity(v) for k, v in value.items()}
    if (
        field == "sample.n"
        and isinstance(value, str)
        and re.fullmatch("[0-9]{1,10}", value)
    ):
        return int(value)
    if (
        field == "sample.complete"
        and isinstance(value, str)
        and value in ("true", "false")
    ):
        return value == "true"
    if field == "value":
        if type(value) is int and abs(value) < 10**24:
            return str(value)
        return _quantity(value)
    return value


_MAPPING_KEYS = {"id", "snapshot", "layout", "fields", "constants", "items"}


def _first_unknown(names, allowed):
    """Name the item to fix. It is a key of the mapping file, never farm data."""
    if not isinstance(names, dict):
        return "mapping"
    return min((str(k) for k in names if k not in allowed), default=None)


def _known_target(k, targets):
    return isinstance(k, str) and (
        k in targets or (k.startswith("scope.") and identifier(k[6:]))
    )


def _map(rows, config, is_csv):
    if not isinstance(config, dict) or set(config) - _MAPPING_KEYS:
        raise InputError("invalid_mapping", field=_first_unknown(config, _MAPPING_KEYS))
    layout = config.get("layout", "observations")
    if layout not in ("observations", "readings"):
        raise InputError("invalid_layout")
    targets = TARGETS | ({"group", "member"} if layout == "readings" else set())
    version = config.get("id")
    source = config.get("snapshot")
    fields, constants = config.get("fields"), config.get("constants", {})
    if isinstance(fields, dict) and isinstance(constants, dict):
        named = {**fields, **constants}
        known = {k for k in named if _known_target(k, targets)}
        if set(named) != known:
            raise InputError("invalid_mapping", field=_first_unknown(named, known))
    if (
        not text(version)
        or not isinstance(fields, dict)
        or not isinstance(constants, dict)
        or set(fields) & set(constants)
        or not ({"value", "sample.values"} & set(fields))
        or {"ref", "value", "sample.values", "part_of"} & set(constants)
        or ("ref" not in fields and not text(source))
        or any(not text(p) for p in fields.values())
    ):
        raise InputError("invalid_mapping")
    if layout == "readings":
        required = {"member", "group", "ref", "value", "survey"}
        if (
            not required <= set(fields)
            or {
                "statistic",
                "sample.values",
                "sample.members",
                "part_of",
                "missing_reason",
            }
            & (set(fields) | set(constants))
            or len({fields[k] for k in ("member", "ref", "value")}) != 3
        ):
            raise InputError("invalid_reading_mapping")
    if "items" in config:
        if is_csv or not text(config["items"]):
            raise InputError("invalid_mapping")
        rows = _extract(rows, config["items"], False, 1)
    if not isinstance(rows, list):
        raise InputError("expected_rows")
    output = []
    for i, raw in enumerate(rows, 1):
        if not isinstance(raw, dict):
            raise InputError("invalid_row", row=i)
        obs = {"mapping": version, "origin": {}}
        for key in sorted(set(fields) | set(constants)):
            declared = key in constants
            val = constants[key] if declared else _extract(raw, fields[key], is_csv, i)
            if val is None or val == "":
                if key != "value":
                    continue
                val = None
            target = obs
            *parents, leaf = key.split(".")
            for part in parents:
                target = target.setdefault(part, {})
            target[leaf] = _convert(val, key)
            obs["origin"][key] = "declared" if declared else "source:" + fields[key]
        if "ref" not in fields:
            # This is a coordinate in an immutable snapshot, never a survey or plant ID.
            obs["ref"] = f"{source}/row-{i}#value"
            obs["origin"]["ref"] = "snapshot_position"
        if not text(obs.get("ref")):
            raise InputError("reference_missing", row=i, field="ref")
        output.append(obs)
    return _group(output) if layout == "readings" else output


def _group(rows):
    """Fold repeat readings by declared group and subject. Never group by date."""
    unique = {}
    for row in rows:
        if any(not text(row.get(k)) for k in ("member", "group", "survey")):
            raise InputError("missing_reading_key")
        if "value" not in row or row["value"] is None:
            raise InputError("missing_reading", field="value")
        if unique.setdefault(row["ref"], row) != row:
            raise InputError("reading_conflict", field="ref")
    groups = {}
    for ref, row in sorted(unique.items()):
        group = row["group"]
        if group in unique:
            raise InputError("group_reference_collision", field="group")
        meta = {
            k: v for k, v in row.items() if k not in ("value", "member", "ref", "group")
        }
        original, values, lineage = groups.setdefault(group, (meta, {}, []))
        if original != meta:
            raise InputError("inconsistent_group", field="group")
        values.setdefault(row["member"], []).append(row["value"])
        lineage.append(ref)
    result = []
    for group, (row, values, lineage) in sorted(groups.items()):
        sample = row.setdefault("sample", {})
        sample["values"] = values
        sample.setdefault("identity", "round_local")
        result.append(
            dict(row, statistic="individuals", ref=group, source_refs=lineage)
        )
    return result


def read(path, mapping=None):
    """Return canonical observations. The caller supplies an authorized snapshot."""
    try:
        p = Path(path)
        is_csv = p.suffix.lower() == ".csv"
        if is_csv:
            with p.open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(stream, strict=True)
                header = next(reader, [])
                if (
                    not header
                    or any(not text(k) for k in header)
                    or len(set(header)) != len(header)
                ):
                    raise InputError("invalid_header")
                rows = []
                for row in reader:
                    if not row:
                        continue
                    if len(row) != len(header):
                        raise InputError("invalid_width", row=reader.line_num)
                    rows.append(dict(zip(header, row)))
        elif p.suffix.lower() == ".json":
            rows = decode(p.read_text(encoding="utf-8-sig"), mapped=mapping is not None)
        else:
            raise InputError("unsupported_format")
        if mapping is None:
            if is_csv:
                raise InputError("mapping_required")
            if not isinstance(rows, list):
                raise InputError("expected_rows")
            return rows
        if isinstance(mapping, (str, Path)):
            mapping = decode(Path(mapping).read_text(encoding="utf-8-sig"))
        return _map(rows, mapping, is_csv)
    except (OSError, UnicodeError, csv.Error):
        raise InputError("unreadable_input") from None
