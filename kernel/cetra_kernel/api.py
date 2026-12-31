# SPDX-License-Identifier: MIT
"""Public, deterministic API. All inputs are caller-authorized snapshots."""

from copy import deepcopy

from .catalog import catalog
from .decisions import Decision
from .observations import prepare
from .primitives import INVALID, QUESTIONS, Stop, need

REQUEST = "cetra.kernel.request/1"


def _run(records, question, pair, window):
    decision = Decision(question)
    try:
        return deepcopy(decision.run(records, question, pair, window))
    except Stop as issue:
        return deepcopy(decision.hold(issue))


def evaluate(observations, question, *, profiles=None, pair=None, window=None):
    """Answer this question alone. A different question never substitutes for it."""
    try:
        need(question in QUESTIONS, "unknown_question", "question")
        records = prepare(observations, catalog(profiles))
    except Stop as issue:
        return Decision(question).hold(issue)
    return _run(records, question, pair, window)


def _suggest(records, window):
    rows = list(records.values())
    questions = ["reported_delta"]
    if any(r["over"] != "time" for r in rows):
        questions.append("sample_mean_delta")
        if any(
            r["profile"].get("period_total")
            and r["statistic"] == "sum"
            and r["when"]
            and r["when"][0] == "interval"
            for r in rows
        ):
            questions.append("sample_rate_delta")
        if any(r["statistic"] == "individuals" for r in rows):
            questions.append("measurement_mean_delta")
        if any(r["profile"]["kind"] in ("count", "amount") for r in rows):
            questions.extend(
                ["baseline_total_delta", "common_total_delta", "baseline_direction"]
            )
    if window is not None or any(r["over"] == "time" for r in rows):
        questions.append("time_mean")
    return questions


def inspect(observations, questions=None, *, profiles=None, pair=None, window=None):
    """Normalize once and return a distinct decision per suggested or requested question."""
    if isinstance(questions, str):
        questions = [questions]
    if questions is not None and (
        not isinstance(questions, (tuple, list)) or not questions
    ):
        return [Decision(None).hold(Stop(INVALID, "invalid_questions", "questions"))]
    try:
        records = prepare(observations, catalog(profiles))
    except Stop as issue:
        return [Decision(q).hold(issue) for q in (questions or [None])]
    if questions is None:
        questions = _suggest(records, window)
    return [
        _run(
            records,
            q,
            None if q == "time_mean" else pair,
            window if q == "time_mean" else None,
        )
        for q in questions
    ]


def decide(request):
    """Language-neutral request envelope. Unknown settings must not be silently ignored."""
    q = request.get("question") if isinstance(request, dict) else None
    if not isinstance(request, dict) or request.get("schema") != REQUEST:
        return Decision(q).hold(Stop(INVALID, "invalid_schema", "schema"))
    if set(request) - {
        "schema",
        "question",
        "observations",
        "profiles",
        "pair",
        "window",
    }:
        return Decision(q).hold(Stop(INVALID, "unsupported_option", "request"))
    if any(k in request and request[k] is None for k in ("profiles", "pair", "window")):
        return Decision(q).hold(Stop(INVALID, "invalid_option", "request"))
    return evaluate(
        request.get("observations"),
        q,
        profiles=request.get("profiles"),
        pair=request.get("pair"),
        window=request.get("window"),
    )
