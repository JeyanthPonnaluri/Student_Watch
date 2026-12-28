"""Routes for the teacher. All of them need the admin token."""

import json

from fastapi import APIRouter, Depends, Request

from . import auth, checks, policy, students, trust
from .auth import reject
from .schemas import Approval
from .service import Service


def teacher_routes(service: Service, admin_token: str, live_agents: bool = False) -> APIRouter:
    def teacher(request: Request) -> None:
        auth.require_admin(request, admin_token)

    router, store = APIRouter(dependencies=[Depends(teacher)]), service.store

    @router.post("/admin/tasks")
    def create_task(body: dict):
        question = str(body.get("question", ""))[:200] or "Who may need support this month?"
        task_id = store.run("INSERT INTO tasks (question) VALUES (?)", question)
        store.log("teacher", "task", f"task {task_id}: {question}")
        return {"task_id": task_id}

    @router.post("/admin/agents/{agent_id}/approve")
    def approve(agent_id: str, body: Approval):
        if not store.agent(agent_id) or body.grant_level not in policy.GRANTS:
            reject(422, "unknown agent or permission")
        store.run("UPDATE agents SET approved=1, grant_level=? WHERE id=?", body.grant_level, agent_id)
        store.log("teacher", "approved", f"{agent_id} may access up to: {body.grant_level}")
        return {"ok": True}

    @router.post("/admin/agents/{agent_id}/{action}")
    def control(agent_id: str, action: str):
        status = {"stop": "stopped", "resume": "active"}.get(action)
        if not status or not store.agent(agent_id):
            reject(404, "unknown agent or action")
        store.run("UPDATE agents SET status=? WHERE id=?", status, agent_id)
        store.log("teacher", action, agent_id)
        return {"ok": True}

    @router.post("/admin/network/{action}")
    def network(action: str):
        if action not in ("stop", "resume"):
            reject(404, "unknown action")
        store.run("DELETE FROM halt")
        if action == "stop":
            store.run("INSERT INTO halt VALUES (1)")
        store.log("teacher", f"network {action}", "all agents")
        return {"ok": True}

    @router.post("/admin/tasks/{task_id}/{decision}")
    def decide(task_id: int, decision: str, body: dict | None = None):
        status = {"approve": "approved", "reject": "rejected"}.get(decision)
        if not status:
            reject(404, "nothing to decide")
        fault = (body or {}).get("fault", "")
        if fault and (decision != "reject" or fault not in list(policy.TEACHER_FAULTS)):
            reject(422, "fault must be quote or help, and only when rejecting")
        # Claimed in one statement, so a double click cannot change trust twice.
        if not store.changed("UPDATE tasks SET status=? WHERE id=? AND status='awaiting_teacher'", status, task_id):
            reject(404, "nothing to decide")
        store.log("teacher", decision, f"support plan for task {task_id}"
                  + {"quote": ": the quote was wrong", "help": ": the suggestions were unhelpful"}.get(fault, ""))
        if decision == "approve":
            judged, points = policy.TEACHER_FAULTS.values(), policy.TEACHER_BONUS
        else:
            judged, points = [policy.TEACHER_FAULTS[fault]] if fault else [], -policy.TEACHER_PENALTY
        for skill in judged:
            row = service.passed(task_id, skill)[0]
            trust.change(store, row["agent_id"], skill, points, f"teacher {status} task {task_id}")
        score_reviewer(task_id, decision, fault)
        return {"ok": True}

    def score_reviewer(task_id: int, decision: str, fault: str) -> None:
        """The reviewer is right if it warned and the teacher found a wrong quote, or neither did."""
        rows = service.passed(task_id, policy.REVIEW_SKILL)
        row = rows[0] if rows else None
        if not row or (decision == "reject" and fault != "quote"):
            return  # a rejection for another reason says nothing about the quotes
        warned = bool(json.loads(row["output"])["doubts"])
        right = warned == (fault == "quote")
        trust.change(store, row["agent_id"], policy.REVIEW_SKILL,
                     policy.REVIEWER_RIGHT if right else -policy.REVIEWER_WRONG,
                     f"teacher {'agreed' if right else 'disagreed'} with its review of task {task_id}")

    @router.get("/admin/state")
    def state():
        """Everything the dashboard shows. Student names are joined only here, for the teacher."""
        names = {r["student_id"]: r["name"] for r in students.load()}
        tasks = store.all("SELECT * FROM tasks WHERE practice=0 ORDER BY id DESC")
        for task in tasks:
            task["steps"] = store.all("SELECT skill, agent_id, status FROM assignments "
                                      "WHERE task_id=? ORDER BY id", task["id"])
            reasons = service.passed_output(task["id"], "explain_signals")
            plans = service.passed_output(task["id"], "plan_support")
            review = service.passed_output(task["id"], policy.REVIEW_SKILL)
            doubted = set(review["doubts"]) if review else set()
            attempts = service.passed(task["id"], "explain_signals")
            first = {r["student_id"]: r["quote"] for r in json.loads(attempts[-1]["output"])["reasons"]} \
                if len(attempts) > 1 else {}
            why = {r["student_id"]: checks.sentence(r["signals"], r["facts"])
                   for r in reasons["reasons"]} if reasons else {}
            found = {r["student_id"]: r["signals"] for r in reasons["reasons"]} if reasons else {}
            facts = {r["student_id"]: r["facts"] for r in reasons["reasons"]} if reasons else {}
            quotes = {r["student_id"]: r["quote"] for r in reasons["reasons"]} if reasons else {}
            # A rewrite replaces the first quote only if the reviewer accepts it: a false alarm
            # would otherwise force a worse sentence on the teacher.
            quotes.update({student: first[student] for student in doubted & set(first)})
            task["plan"] = [{"student": names.get(p["student_id"], p["student_id"]),
                             "why": why.get(p["student_id"], ""),
                             "facts": facts.get(p["student_id"], {}),
                             "signals": found.get(p["student_id"], []),
                             "doubted": p["student_id"] in doubted,
                             "replaced_quote": first.get(p["student_id"], "")
                             if first.get(p["student_id"]) != quotes.get(p["student_id"]) else "",
                             "quote": quotes.get(p["student_id"], ""),
                             "actions": [a["code"] for a in p["actions"]], "note": p.get("note", "")}
                            for p in plans["plans"]] if plans else []
        return {
            "agents": service.profiles(), "tasks": tasks,
            "halted": store.halted(),
            "can_ask": live_agents,  # only separate agent processes pick up further requests
            "reviews": store.all("SELECT * FROM reviews ORDER BY id DESC LIMIT 20"),
            "log": store.all("SELECT * FROM log ORDER BY id DESC LIMIT 100"),
        }

    return router
