"""HTTP API. Agent routes need a signature; teacher routes need the admin token."""

import json
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from . import auth, checks, identity, policy, students, trust
from .auth import reject
from .store import Store

DASHBOARD = Path(__file__).resolve().parent.parent / "dashboard" / "index.html"


class Registration(BaseModel):
    agent_id: str = Field(min_length=3, max_length=30, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    owner: str = Field(min_length=1, max_length=40)
    public_key: str
    skills: list[str] = Field(min_length=1)


class Approval(BaseModel):
    grant_level: str = "records"


class Assignment(BaseModel):
    skill: str
    agent_id: str
    reason: str = Field(max_length=300)


class Submission(BaseModel):
    output: dict


class Message(BaseModel):
    to: str = Field(min_length=1, max_length=30)
    text: str = Field(max_length=4000)


class Review(BaseModel):
    subject: str
    stars: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=300)


def parse(model: type[BaseModel], body: bytes):
    try:
        return model.model_validate_json(body)
    except ValidationError:
        reject(422, "invalid request body")


def create_app(store: Store, admin_token: str) -> FastAPI:
    app = FastAPI(title="StudentWatch gateway")

    def agent_request(signed=Depends(auth.signed)) -> tuple[dict, bytes]:
        claimed, fields, body = signed
        return auth.authenticate(store, claimed, fields, body), body

    def teacher(request: Request) -> None:
        auth.require_admin(request, admin_token)

    def profiles(only: str | None = None) -> list[dict]:
        """Two queries however many agents there are, which matters with a remote database."""
        rows = store.all("SELECT * FROM agents ORDER BY id")
        scores = {(r["agent_id"], r["skill"]): r["score"] for r in store.all("SELECT * FROM reputation")}
        found = []
        for row in rows:
            if only and row["id"] != only:
                continue
            skills = json.loads(row["skills"])
            own = {s: scores.get((row["id"], s), policy.START_SCORE) for s in skills}
            found.append({
                "id": row["id"], "owner": row["owner"], "skills": skills,
                "approved": bool(row["approved"]), "status": row["status"],
                "owner_allows": row["grant_level"], "scores": own,
                "data_access": {s: trust.level_for(row, own[s]) for s in skills},
            })
        return found

    def records_for(task: dict) -> list[dict]:
        return students.practice_set() if task["practice"] else students.load()

    def my_assignment(task_id: int, agent: dict) -> tuple[dict, dict]:
        task = store.one("SELECT * FROM tasks WHERE id=?", task_id)
        row = store.one("SELECT * FROM assignments WHERE task_id=? AND agent_id=? AND status='assigned'",
                        task_id, agent["id"])
        if not task or not row:
            reject(403, "you have no open assignment on this task")
        return task, row

    def passed_output(task_id: int, skill: str) -> dict | None:
        row = store.one("SELECT output FROM assignments WHERE task_id=? AND skill=? AND status='passed'",
                        task_id, skill)
        return json.loads(row["output"]) if row else None

    def guard_leak(sender: dict, text: str, anywhere: bool) -> None:
        """Freeze the sender on a leak. In free-form text, any student id at all is one."""
        ids = {found.upper() for found in students.ID_PATTERN.findall(text)}
        decoys = store.all("SELECT student_id, agent_id FROM decoys")
        if not ids & {d["student_id"] for d in decoys} and not (anywhere and ids):
            return
        culprits = {sender["id"]: "student data sent outside its task"}
        # Blame the source of a copy only if the text could have come from that copy alone:
        # all of its decoys and no id outside it. Listing every possible id proves nothing.
        real = {r["student_id"] for r in students.load()}
        for holder in {d["agent_id"] for d in decoys}:
            own = {d["student_id"] for d in decoys if d["agent_id"] == holder}
            if holder != sender["id"] and own <= ids <= own | real:
                culprits[holder] = "holds the copy this data came from"
        for agent_id, why in sorted(culprits.items()):
            store.run("UPDATE agents SET status='frozen' WHERE id=?", agent_id)
            store.log(agent_id, "frozen", why)
            trust.change_all(store, store.agent(agent_id), -policy.LEAK_PENALTY, "data leak")
        reject(403, "blocked: student data leak. The agent is frozen until a teacher reviews it")

    # ----- agents -----

    @app.post("/register")
    def register(signed=Depends(auth.signed)):
        claimed, fields, body = signed
        new = parse(Registration, body)
        # The caller must prove it holds the private key it is registering.
        if claimed != new.agent_id or not identity.verify(new.public_key, body=body, **fields):
            reject(401, "bad signature")
        auth.check_fresh(store, claimed, fields)
        if students.ID_PATTERN.search(f"{new.agent_id} {new.owner}"):  # both are public
            reject(422, "name and owner must not contain student ids")
        if set(new.skills) - set(policy.SKILLS):
            reject(422, "unknown skill")
        if store.agent(new.agent_id) or store.one("SELECT 1 FROM agents WHERE public_key=?", new.public_key):
            store.log(new.agent_id, "rejected", "tried to register an identity that already exists")
            reject(409, "identity already registered")
        store.run("INSERT INTO agents (id, owner, public_key, skills) VALUES (?,?,?,?)",
                  new.agent_id, new.owner, new.public_key, json.dumps(new.skills))
        store.log(new.agent_id, "registered", f"claims owner {new.owner}; awaiting school approval")
        return profiles(only=new.agent_id)[0]

    @app.get("/agents")
    def agents():
        return profiles()

    @app.get("/discover/{skill}")
    def discover(skill: str, auth_=Depends(agent_request)):
        """Eligible partners, best first. Reviews are deliberately not an input."""
        eligible = [p for p in profiles() if skill in p["skills"] and p["approved"] and p["status"] == "active"
                    and p["data_access"][skill] == "records"]
        return sorted(eligible, key=lambda p: (-p["scores"][skill], p["id"]))

    @app.post("/tasks/{task_id}/assign")
    def assign(task_id: int, auth_=Depends(agent_request)):
        coordinator, body = auth_
        choice = parse(Assignment, body)
        if "coordinate" not in coordinator["skills"] or not coordinator["approved"]:
            reject(403, "only an approved coordinator can assign work")
        if trust.score(store, coordinator["id"], "coordinate") < policy.RECORDS_THRESHOLD:
            reject(403, "the coordinator's trust is too low to assign work")
        guard_leak(coordinator, choice.reason, anywhere=True)
        worker = store.agent(choice.agent_id)
        if not store.one("SELECT 1 FROM tasks WHERE id=? AND status='open' AND practice=0", task_id):
            reject(404, "no such open task")
        if choice.skill not in policy.WORK_SKILLS or not worker or choice.skill not in worker["skills"]:
            reject(422, "that agent does not have that skill")
        if not worker["approved"] or worker["status"] != "active" \
                or trust.data_level(store, worker, choice.skill) != "records":
            reject(403, "that agent is not allowed to take this work")
        if passed_output(task_id, choice.skill) is not None:
            reject(409, "that step is already done")
        # Whoever held this step before loses it, so a resumed agent cannot submit late.
        store.run("UPDATE assignments SET status='replaced' WHERE task_id=? AND skill=? AND status='assigned'",
                  task_id, choice.skill)
        store.run("INSERT INTO assignments (task_id, skill, agent_id) VALUES (?,?,?)",
                  task_id, choice.skill, worker["id"])
        store.log(coordinator["id"], "assigned",
                  f"task {task_id} {choice.skill} -> {worker['id']}: {choice.reason}")
        return {"ok": True}

    @app.post("/practice/{skill}")
    def practice(skill: str, auth_=Depends(agent_request)):
        """A newcomer earns its first score on synthetic data, up to the threshold only."""
        agent, _ = auth_
        if skill not in agent["skills"] or skill not in policy.WORK_SKILLS:
            reject(422, "not one of your work skills")
        if trust.score(store, agent["id"], skill) >= policy.RECORDS_THRESHOLD:
            reject(403, "practice is only for building a first score")
        store.run("UPDATE assignments SET status='replaced' WHERE agent_id=? AND skill=? AND status='assigned' "
                  "AND task_id IN (SELECT id FROM tasks WHERE practice=1)", agent["id"], skill)
        task_id = store.run("INSERT INTO tasks (question, practice) VALUES ('practice', 1)")
        store.run("INSERT INTO assignments (task_id, skill, agent_id) VALUES (?,?,?)",
                  task_id, skill, agent["id"])
        return {"task_id": task_id}

    @app.get("/tasks/{task_id}/data")
    def data(task_id: int, auth_=Depends(agent_request)):
        """Each skill gets only what it needs, and only if owner and score both allow it."""
        agent, _ = auth_
        task, row = my_assignment(task_id, agent)
        records, skill = records_for(task), row["skill"]
        if not task["practice"] and trust.data_level(store, agent, skill) != "records":
            return {"summary": students.aggregate(records)}
        # Each later step works from what the step before it actually delivered.
        previous = None
        if skill != "find_signals" and not task["practice"]:
            previous = passed_output(task_id, policy.WORK_SKILLS[policy.WORK_SKILLS.index(skill) - 1])
            if previous is None:
                reject(409, "an earlier step has not passed yet")
        flagged = checks.expected_flags(records)
        if skill == "find_signals":
            visible = [students.without_comment(r) for r in records]
            if not task["practice"]:
                taken = {r["student_id"] for r in records}
                visible += [students.without_comment(d) for d in
                            students.decoys_for(store, agent["id"], task_id, taken)]
            visible.sort(key=lambda r: r["student_id"])
            result = {"records": visible}
        elif skill == "explain_signals":
            if previous:
                flagged = {f["student_id"]: f["signals"] for f in previous["flags"]}
            result = {"records": [{**students.without_name(r), "signals": flagged[r["student_id"]]}
                                  for r in records if r["student_id"] in flagged]}
        else:
            if previous:
                flagged = {r["student_id"]: r["signals"] for r in previous["reasons"]}
            result = {"flags": [{"student_id": i, "signals": s} for i, s in sorted(flagged.items())]}
        store.log(agent["id"], "read data", f"task {task_id}: needed for {skill}")
        return result

    @app.post("/tasks/{task_id}/submit")
    def submit(task_id: int, auth_=Depends(agent_request)):
        agent, body = auth_
        task, row = my_assignment(task_id, agent)
        output = parse(Submission, body).output
        guard_leak(agent, json.dumps(output), anywhere=False)
        skill = row["skill"]
        earlier = policy.WORK_SKILLS[:policy.WORK_SKILLS.index(skill)]
        if not task["practice"] and any(passed_output(task_id, s) is None for s in earlier):
            reject(409, "an earlier step has not passed yet")
        # Claim the job first: only one of several simultaneous submits can be paid.
        if not store.changed("UPDATE assignments SET status='checking' WHERE id=? AND status='assigned'", row["id"]):
            reject(409, "this work has already been submitted")
        problems = checks.run(skill, output, records_for(task))
        status = "failed" if problems else "passed"
        feedback = "; ".join(problems) or "matches an independent re-check"
        store.run("UPDATE assignments SET status=?, output=?, feedback=? WHERE id=?",
                  status, json.dumps(output), feedback, row["id"])
        store.log(agent["id"], f"work {status}", f"task {task_id} {skill}: {feedback}")
        if problems:
            trust.fail(store, agent["id"], skill)
        else:
            points = policy.PASS_POINTS
            if task["practice"]:  # practice can reach the threshold and never pass it
                points = max(0, min(points, policy.RECORDS_THRESHOLD - trust.score(store, agent["id"], skill)))
            trust.change(store, agent["id"], skill, points, "checked work")
            if not task["practice"] and skill == policy.WORK_SKILLS[-1]:
                store.run("UPDATE tasks SET status='awaiting_teacher' WHERE id=?", task_id)
        return {"status": status, "feedback": feedback}

    @app.post("/messages")
    def message(auth_=Depends(agent_request)):
        agent, body = auth_
        msg = parse(Message, body)
        guard_leak(agent, f"{msg.to} {msg.text}", anywhere=True)
        store.log(agent["id"], "message", f"to {msg.to}: {msg.text[:200]}")
        return {"ok": True}

    @app.post("/reviews")
    def review(auth_=Depends(agent_request)):
        """Reviews are shown to people but never change a score."""
        agent, body = auth_
        item = parse(Review, body)
        guard_leak(agent, f"{item.subject} {item.comment}", anywhere=True)
        store.run("INSERT INTO reviews (reviewer, subject, stars, comment) VALUES (?,?,?,?)",
                  agent["id"], item.subject, item.stars, item.comment)
        store.log(agent["id"], "review", f"{item.stars} stars for {item.subject}; unverified, score unchanged")
        return {"counted_in_score": False}

    # ----- teacher -----

    @app.post("/admin/tasks", dependencies=[Depends(teacher)])
    def create_task(body: dict):
        question = str(body.get("question", ""))[:200] or "Who may need support this month?"
        task_id = store.run("INSERT INTO tasks (question) VALUES (?)", question)
        store.log("teacher", "task", f"task {task_id}: {question}")
        return {"task_id": task_id}

    @app.post("/admin/agents/{agent_id}/approve", dependencies=[Depends(teacher)])
    def approve(agent_id: str, body: Approval):
        if not store.agent(agent_id) or body.grant_level not in policy.GRANTS:
            reject(422, "unknown agent or permission")
        store.run("UPDATE agents SET approved=1, grant_level=? WHERE id=?", body.grant_level, agent_id)
        store.log("teacher", "approved", f"{agent_id} may access up to: {body.grant_level}")
        return {"ok": True}

    @app.post("/admin/agents/{agent_id}/{action}", dependencies=[Depends(teacher)])
    def control(agent_id: str, action: str):
        status = {"stop": "stopped", "resume": "active"}.get(action)
        if not status or not store.agent(agent_id):
            reject(404, "unknown agent or action")
        store.run("UPDATE agents SET status=? WHERE id=?", status, agent_id)
        store.log("teacher", action, agent_id)
        return {"ok": True}

    @app.post("/admin/network/{action}", dependencies=[Depends(teacher)])
    def network(action: str):
        if action not in ("stop", "resume"):
            reject(404, "unknown action")
        store.run("DELETE FROM halt")
        if action == "stop":
            store.run("INSERT INTO halt VALUES (1)")
        store.log("teacher", f"network {action}", "all agents")
        return {"ok": True}

    @app.post("/admin/tasks/{task_id}/{decision}", dependencies=[Depends(teacher)])
    def decide(task_id: int, decision: str):
        status = {"approve": "approved", "reject": "rejected"}.get(decision)
        if not status or not store.one("SELECT 1 FROM tasks WHERE id=? AND status='awaiting_teacher'", task_id):
            reject(404, "nothing to decide")
        store.run("UPDATE tasks SET status=? WHERE id=?", status, task_id)
        store.log("teacher", decision, f"support plan for task {task_id}")
        return {"ok": True}

    @app.get("/admin/state", dependencies=[Depends(teacher)])
    def state():
        """Everything the dashboard shows. Student names are joined only here, for the teacher."""
        names = {r["student_id"]: r["name"] for r in students.load()}
        tasks = store.all("SELECT * FROM tasks WHERE practice=0 ORDER BY id DESC")
        for task in tasks:
            task["steps"] = store.all("SELECT skill, agent_id, status FROM assignments "
                                      "WHERE task_id=? ORDER BY id", task["id"])
            reasons = passed_output(task["id"], "explain_signals")
            plans = passed_output(task["id"], "plan_support")
            why = {r["student_id"]: checks.sentence(r["signals"], r["facts"])
                   for r in reasons["reasons"]} if reasons else {}
            quotes = {r["student_id"]: r["quote"] for r in reasons["reasons"]} if reasons else {}
            task["plan"] = [{"student": names.get(p["student_id"], p["student_id"]),
                             "why": why.get(p["student_id"], ""),
                             "quote": quotes.get(p["student_id"], ""),
                             "actions": [a["code"] for a in p["actions"]], "note": p.get("note", "")}
                            for p in plans["plans"]] if plans else []
        return {
            "agents": profiles(), "tasks": tasks,
            "halted": store.halted(),
            "reviews": store.all("SELECT * FROM reviews ORDER BY id DESC LIMIT 20"),
            "log": store.all("SELECT * FROM log ORDER BY id DESC LIMIT 100"),
        }

    @app.get("/")
    def dashboard():
        return FileResponse(DASHBOARD)

    return app
