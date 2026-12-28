"""The quote test's own arithmetic. No key or network needed."""

import json

import httpx

from agents.gemini import GeminiQuotePicker
from evals import cases, run
from evals.label import parse

ROWS = [
    {"id": "A", "group": "g", "signals": ["attendance"], "comment": "Likes art. Is often away.", "accepted": [2]},
    {"id": "B", "group": "g", "signals": ["marks_drop"], "comment": "Got lost in algebra. Likes art.", "accepted": [1]},
]


def picker(handler):
    return GeminiQuotePicker("fake-key", transport=httpx.MockTransport(handler))


def reply(quote_for):
    def handler(request):
        sent = json.loads(json.loads(request.content)["contents"][0]["parts"][0]["text"])
        quotes = [{"case": c["case"], "quote": quote_for(c)} for c in sent]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps({"quotes": quotes})}]}}]})

    return handler


def play(handler):
    return run.run_gemini(picker(handler), ROWS, runs=2, waits=(), pause=0)


def test_right_wrong_and_invalid_are_told_apart():
    assert [run.judge(ROWS[0], q) for q in ("Is often away.", "Likes art.", "Is lazy.", None)] == \
        ["right", "wrong", "invalid", "invalid"]


def test_report_counts_match_the_answers():
    answers, seconds, errors = play(reply(lambda c: "Likes art."))
    text = run.report(ROWS, answers, seconds, errors, "fake")
    assert "| g | 2 | 0/2, 0/2 | 1/2 | 1/2 | 1.0/2 |" in text
    assert "Same answer in every run: 2 of 2" in text and "missed in 2 of 2 runs" in text


def test_failed_calls_are_not_scored_or_replaced_by_the_rule():
    answers, seconds, errors = play(lambda request: httpx.Response(503))
    assert {a["verdict"] for r in answers for a in r.values()} == {"failed"}
    assert "0/0, 0/0" in run.report(ROWS, answers, seconds, errors, "fake")


def test_cases_survive_saving_and_labels_are_checked(tmp_path):
    cases.save(ROWS, tmp_path / "c.csv")
    assert cases.load(tmp_path / "c.csv") == ROWS
    assert parse("1 3", 3) == [1, 3] and parse("4", 3) is None and parse("x", 3) is None
