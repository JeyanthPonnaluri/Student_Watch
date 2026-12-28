"""Routes for agents. Every one except registration and the public list needs a signature."""

import json

from fastapi import APIRouter, Depends

from . import auth, checks, identity, policy, students, trust
from .auth import reject
from .schemas import Assignment, Message, Registration, Review, Submission, parse
from .service import Service


def agent_routes(service: Service, max_agents: int | None = None) -> APIRouter:
    router, store = APIRouter(), service.store

    def agent_request(signed=Depends(auth.signed)) -> tuple[dict, bytes]:
        claimed, fields, body = signed
        return auth.authenticate(store, claimed, fields, body), body

    def quiet_request(signed=Depends(auth.signed)) -> tuple[dict, bytes]:
        """For routes that are polled: a stopped agent must not flood the log by asking."""
        claimed, fields, body = signed
        return auth.authenticate(store, claimed, fields, body, log_refusal=False), body

    @router.post("/register")
    def register(signed=Depends(auth.signed)):
        claimed, fields, body = signed
        new = parse(Registration, body)
        # The caller must prove it holds the private key it is registering.
        if claimed != new.agent_id or not identity.verify(new.public_key, body=body, **fields):
            reject(401, "bad signature")
        auth.check_fresh(store, claimed, fields)
        if max_agents is not None and len(store.all("SELECT id FROM agents")) >= max_agents:
            reject(403, "registration is closed on this hosted demo")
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
        return service.profiles(only=new.agent_id)[0]

    @router.get("/agents")
    def agents():
        return service.profiles()

    @router.get("/work")
    def work(auth_=Depends(quiet_request)):
        """A worker asks what it has been assigned."""
        agent, _ = auth_
        return store.all("SELECT task_id, skill FROM assignments WHERE agent_id=? AND status='assigned'",
                         agent["id"])

    def coordinating(agent: dict) -> None:
        if "coordinate" not in agent["skills"] or not agent["approved"]:
            reject(403, "only an approved coordinator can do this")

    @router.get("/tasks/open")
    def open_tasks(auth_=Depends(quiet_request)):
        """Teacher requests that nobody has started."""
        coordinating(auth_[0])
        return store.all("SELECT id, question FROM tasks WHERE status='open' AND practice=0 "
                         "AND id NOT IN (SELECT task_id FROM assignments) ORDER BY id")

    @router.get("/tasks/{task_id}/steps/{skill}")
    def step_status(task_id: int, skill: str, auth_=Depends(quiet_request)):
        coordinating(auth_[0])
        row = store.one("SELECT agent_id, status, feedback FROM assignments WHERE task_id=? AND skill=? "
                        "ORDER BY id DESC LIMIT 1", task_id, skill)
        if not row:
            reject(404, "that step has not been assigned")
        return {**row, "agent_status": store.agent(row["agent_id"])["status"]}

    @router.get("/tasks/{task_id}/revision")
    def revision(task_id: int, auth_=Depends(quiet_request)):
        """Only yes or no: the coordinator never learns which students are involved."""
        coordinating(auth_[0])
        return {"needed": service.needs_revision(task_id)}

    @router.post("/tasks/{task_id}/give-up")
    def give_up(task_id: int, auth_=Depends(agent_request)):
        """No eligible agent could finish, so the teacher is told instead of left waiting."""
        coordinating(auth_[0])
        if store.changed("UPDATE tasks SET status='failed' WHERE id=? AND status='open'", task_id):
            store.log(auth_[0]["id"], "gave up", f"task {task_id}: no eligible agent could finish it")
        return {"ok": True}

    @router.get("/discover/{skill}")
    def discover(skill: str, auth_=Depends(agent_request)):
        """Eligible partners, best first. Reviews are deliberately not an input."""
        eligible = [p for p in service.profiles() if skill in p["skills"] and p["approved"] and p["status"] == "active"
                    and p["data_access"][skill] == "records"]
        return sorted(eligible, key=lambda p: (-p["scores"][skill], p["id"]))

    @router.post("/tasks/{task_id}/assign")
    def assign(task_id: int, auth_=Depends(agent_request)):
        coordinator, body = auth_
        choice = parse(Assignment, body)
        if "coordinate" not in coordinator["skills"] or not coordinator["approved"]:
            reject(403, "only an approved coordinator can assign work")
        if trust.score(store, coordinator["id"], "coordinate") < policy.RECORDS_THRESHOLD:
            reject(403, "the coordinator's trust is too low to assign work")
        service.guard_leak(coordinator, choice.reason, anywhere=True)
        worker = store.agent(choice.agent_id)
        if not store.one("SELECT 1 FROM tasks WHERE id=? AND status='open' AND practice=0", task_id):
            reject(404, "no such open task")
        if choice.skill not in policy.SKILLS[1:] or not worker or choice.skill not in worker["skills"]:
            reject(422, "that agent does not have that skill")
        if not worker["approved"] or worker["status"] != "active" \
                or trust.data_level(store, worker, choice.skill) != "records":
            reject(403, "that agent is not allowed to take this work")
        redo = (choice.skill == "explain_signals" and service.needs_revision(task_id)
                or choice.skill == policy.REVIEW_SKILL and service.review_is_stale(task_id))
        if service.passed_output(task_id, choice.skill) is not None and not redo:
            reject(409, "that step is already done")
        if redo and choice.skill == "explain_signals" \
                and service.passed(task_id, choice.skill)[0]["agent_id"] == worker["id"]:
            reject(403, "a rewrite must go to a different agent")
        if choice.skill == policy.REVIEW_SKILL:
            explained = service.passed(task_id, "explain_signals")
            if not explained:
                reject(409, "there are no quotes to review yet")
            if store.agent(explained[0]["agent_id"])["owner"] == worker["owner"]:
                reject(403, "the reviewer must have a different owner from the agent it reviews")
        # Whoever held this step before loses it, so a resumed agent cannot submit late.
        store.run("UPDATE assignments SET status='replaced' WHERE task_id=? AND skill=? AND status='assigned'",
                  task_id, choice.skill)
        store.run("INSERT INTO assignments (task_id, skill, agent_id) VALUES (?,?,?)",
                  task_id, choice.skill, worker["id"])
        store.log(coordinator["id"], "assigned",
                  f"task {task_id} {choice.skill} -> {worker['id']}: {choice.reason}")
        return {"ok": True}

    @router.post("/practice/{skill}")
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

    @router.get("/tasks/{task_id}/data")
    def data(task_id: int, auth_=Depends(agent_request)):
        """Each skill gets only what it needs, and only if owner and score both allow it."""
        agent, _ = auth_
        task, row = service.my_assignment(task_id, agent)
        records, skill = service.records_for(task), row["skill"]
        if not task["practice"] and trust.data_level(store, agent, skill) != "records":
            return {"summary": students.aggregate(records)}
        # Each later step works from what the step before it actually delivered.
        previous = None
        if skill == policy.REVIEW_SKILL:
            # Only the flag and the chosen sentence: the rest of the comment, and any instruction
            # hidden in it, never reaches the reviewer.
            quoted = service.passed_output(task_id, "explain_signals")["reasons"]
            store.log(agent["id"], "read data", f"task {task_id}: needed for {skill}")
            return {"records": [{k: r[k] for k in ("student_id", "signals", "quote")} for r in quoted]}
        if skill != "find_signals" and not task["practice"]:
            previous = service.passed_output(task_id, policy.WORK_SKILLS[policy.WORK_SKILLS.index(skill) - 1])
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
            if not task["practice"] and service.needs_revision(task_id):
                doubted = set(service.passed_output(task_id, policy.REVIEW_SKILL)["doubts"])
                chosen = {r["student_id"]: r["quote"]
                          for r in service.passed_output(task_id, "explain_signals")["reasons"]}
                for r in result["records"]:  # keep what was not questioned, avoid what was
                    r["rejected" if r["student_id"] in doubted else "keep"] = chosen[r["student_id"]]
        else:
            if previous:
                flagged = {r["student_id"]: r["signals"] for r in previous["reasons"]}
            result = {"flags": [{"student_id": i, "signals": s} for i, s in sorted(flagged.items())]}
        store.log(agent["id"], "read data", f"task {task_id}: needed for {skill}")
        return result

    @router.post("/tasks/{task_id}/submit")
    def submit(task_id: int, auth_=Depends(agent_request)):
        agent, body = auth_
        task, row = service.my_assignment(task_id, agent)
        output = parse(Submission, body).output
        service.guard_leak(agent, json.dumps(output), anywhere=False)
        skill = row["skill"]
        reviewing = skill == policy.REVIEW_SKILL
        earlier = () if reviewing else policy.WORK_SKILLS[:policy.WORK_SKILLS.index(skill)]
        if not task["practice"] and any(service.passed_output(task_id, s) is None for s in earlier):
            reject(409, "an earlier step has not passed yet")
        # Claim the job first: only one of several simultaneous submits can be paid.
        if not store.changed("UPDATE assignments SET status='checking' WHERE id=? AND status='assigned'", row["id"]):
            reject(409, "this work has already been submitted")
        rewrite = skill == "explain_signals" and bool(service.passed(task_id, skill))
        problems = checks.run(skill, output, service.records_for(task))
        status = "failed" if problems else "passed"
        feedback = "; ".join(problems) or ("received; the teacher judges it" if reviewing
                                           else "matches an independent re-check")
        store.run("UPDATE assignments SET status=?, output=?, feedback=? WHERE id=?",
                  status, json.dumps(output), feedback, row["id"])
        store.log(agent["id"], f"work {status}", f"task {task_id} {skill}: {feedback}")
        if problems:
            trust.fail(store, agent["id"], skill)
        elif not (reviewing or rewrite):  # nothing for opinions, or for work a second opinion reopened
            # Practice can reach the threshold and never pass it, however many arrive at once.
            ceiling = policy.RECORDS_THRESHOLD if task["practice"] else 100
            trust.change(store, agent["id"], skill, policy.PASS_POINTS, "checked work", ceiling)
            if not task["practice"] and skill == policy.WORK_SKILLS[-1]:
                store.run("UPDATE tasks SET status='awaiting_teacher' WHERE id=?", task_id)
        return {"status": status, "feedback": feedback}

    @router.post("/messages")
    def message(auth_=Depends(agent_request)):
        agent, body = auth_
        msg = parse(Message, body)
        service.guard_leak(agent, f"{msg.to} {msg.text}", anywhere=True)
        store.log(agent["id"], "message", f"to {msg.to}: {msg.text[:200]}")
        return {"ok": True}

    @router.post("/reviews")
    def review(auth_=Depends(agent_request)):
        """Reviews are shown to people but never change a score."""
        agent, body = auth_
        item = parse(Review, body)
        service.guard_leak(agent, f"{item.subject} {item.comment}", anywhere=True)
        store.run("INSERT INTO reviews (reviewer, subject, stars, comment) VALUES (?,?,?,?)",
                  agent["id"], item.subject, item.stars, item.comment)
        store.log(agent["id"], "review", f"{item.stars} stars for {item.subject}; unverified, score unchanged")
        return {"counted_in_score": False}

    return router
