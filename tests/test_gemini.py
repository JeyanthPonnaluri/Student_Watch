"""The model is faked here: no network and no key needed."""

import json

import httpx

from agents.gemini import GeminiWriter
from agents.workers import SupportPlanner
from gateway import checks

FLAGS = {"flags": [{"student_id": "S-1042", "signals": ["attendance"]}]}


def planner_with(handler) -> SupportPlanner:
    planner = SupportPlanner(None, "planner")
    planner.writer = GeminiWriter("fake-key", transport=httpx.MockTransport(handler))
    return planner


def reply(code: str):
    plans = {"plans": [{"case": 0, "note": "Check in kindly.",
                        "actions": [{"signal": "attendance", "code": code}]}]}

    def handler(request):
        assert b"S-1042" not in request.content  # ids never leave the school
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(plans)}]}}]})

    return handler


def test_approved_model_choice_is_used():
    planner = planner_with(reply("attendance_mentor"))
    plan = planner.work(FLAGS)["plans"][0]
    assert plan["actions"][0]["code"] == "attendance_mentor" and planner.source == "model"


def test_unapproved_action_is_replaced():
    plan = planner_with(reply("expel_student")).work(FLAGS)["plans"][0]
    assert plan["actions"][0]["code"] == "family_check_in"


def test_outage_falls_back_to_rules():
    planner = planner_with(lambda request: httpx.Response(500))
    output = planner.work(FLAGS)
    assert planner.source.startswith("rules")
    records = [{"student_id": "S-1042", "attendance": 60, "previous_marks": 70,
                "current_marks": 70, "missed_homework": 0}]
    assert checks.plan_support(output, records) == []


def test_busy_model_is_replaced_by_the_backup():
    working = reply("attendance_mentor")
    planner = planner_with(lambda r: httpx.Response(503) if "3.1-flash-lite" in str(r.url) else working(r))
    assert planner.work(FLAGS)["plans"][0]["actions"][0]["code"] == "attendance_mentor"
