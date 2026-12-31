# SPDX-License-Identifier: MIT
"""One data file per farming type. Adding a type needs no change to the rules."""

import json
from importlib.resources import files


def farms():
    return sorted(
        p.name[:-5] for p in files(__package__).iterdir() if p.name.endswith(".json")
    )


def metrics(farm):
    if farm not in farms():
        raise ValueError(f"Unknown farm {farm!r}. Choose from {farms()}.")
    text = files(__package__).joinpath(farm + ".json").read_text(encoding="utf-8")
    return json.loads(text)["metrics"]


def definition(farm, metric=None):
    known = metrics(farm)
    if metric is None and len(known) == 1:
        metric = next(iter(known))
    if metric not in known:
        raise ValueError(f"Choose a metric for {farm!r} from {sorted(known)}.")
    return dict(known[metric], farm=farm, metric=metric)
