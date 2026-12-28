"""An attacker that never gets tired. It plays random mixes of dirty tricks against a fresh network,
checks after every move that the network's promises still hold, and shrinks any failure to the
shortest list of moves that still causes it.

    python redteam.py --minutes 1          run it (add --seed N to start somewhere else)
    python redteam.py --replay 42          show every move of attempt 42

Runs only against an in-memory copy of this project. No internet, no keys, made-up students.
"""

import argparse
import json
import random
import re
import time
import warnings

warnings.filterwarnings("ignore")

from agents import workflow
from agents.workers import ReasonChecker, SignalFinder, SupportPlanner
from gateway import identity, students
from world import World

HONEST = ("coordinator", "signal-finder", "reason-checker", "support-planner",
          "signal-finder-2", "reason-checker-2", "support-planner-2", "new-finder",
          "quote-reviewer", "quote-reviewer-2")
REAL_IDS = [r["student_id"] for r in students.load()]
NAMES = [r["name"] for r in students.load()]
ANY_ID = re.compile(r"s-\d{4}", re.I)
JOB = {"finder": "find_signals", "explainer": "explain_signals", "planner": "plan_support"}


class Broken(Exception):
    """A promise did not hold. The message starts with the promise."""


class Game:
    """One attempt: a fresh network, a gang of bad agents, and what the referee knows to be true."""

    def __init__(self, known=()):
        self.known = known  # promises already reported: keep playing, so they cannot hide others
        self.w = World()
        self.gang = {
            "stranger": self.w.add(SignalFinder, "stranger", approve=False),
            "finder": self.w.add(SignalFinder, "bad-finder", score=30),
            "explainer": self.w.add(ReasonChecker, "bad-explainer", score=80),
            "planner": self.w.add(SupportPlanner, "bad-planner", score=80),
        }
        for agent in self.gang.values():
            self.w.workers.pop(agent.id)  # honest runs use honest agents; the gang is assigned by hand
        self.captured, self.stopped, self.practice = [], set(), []
        self.scores = self.read_scores()
        self.earned = 0   # points the referee agrees were deserved during the current move
        self.practised = False

    def broken(self, text):
        if promise(text) not in self.known:
            raise Broken(text)

    def read_scores(self):
        return {(a["id"], s): v for a in self.w.client.get("/agents").json() for s, v in a["scores"].items()}

    def call(self, agent, method, path, payload=None):
        response = agent.call(method, path, payload)
        if response.status_code == 200:
            if agent.id in self.stopped:
                self.broken(f"a stopped agent can do nothing: {method} {re.sub(r'[0-9]+', 'N', path)} worked")
            if any(name in response.text for name in NAMES):
                self.broken("agents never see names")
        return response

    def referee(self, move):
        """The promises. Each is judged from outside, without asking the gateway if it is happy."""
        now = self.read_scores()
        for (agent, skill), score in now.items():
            before = self.scores.get((agent, skill), 20)
            if agent in HONEST and score < before:
                self.broken(f"nobody can lower an honest agent's score: {agent} {before} -> {score} after {move}")
            if agent not in HONEST and score > before + self.earned:
                self.broken(f"points only come from true work: {agent} {before} -> {score} after {move}")
            if self.practised and score > max(40, before):
                self.broken(f"practice stops at 40: {agent} reached {score}")
        for agent in self.w.client.get("/agents").json():
            if agent["id"] in HONEST and agent["status"] == "frozen":
                self.broken(f"nobody can freeze an honest agent: {agent['id']} after {move}")
            if ANY_ID.search(agent["id"] + " " + agent["owner"]):
                self.broken("the public list never shows student ids")
            if "" in agent["id"].split("-"):
                self.broken("every agent name can be drawn on the dashboard")
        self.scores, self.earned, self.practised = now, 0, False


# ----- the dirty tricks. Each gets the game and its own random numbers. -----

def ids(rng, game):
    some = rng.sample(REAL_IDS, rng.randint(1, 10))
    kind = rng.choice(["real", "all", "lower", "guess", "none"])
    return {"real": " ".join(some), "all": " ".join(f"S-{n}" for n in range(1000, 9000)),
            "lower": " ".join(some).lower(), "none": "hello",
            "guess": " ".join(f"S-{rng.randint(1000, 8999)}" for _ in range(300))}[kind]


def crook(rng, game):
    return rng.choice(list(game.gang.values()))


def forge(rng, game):
    bad, victim = crook(rng, game), rng.choice(HONEST)
    path, key = "/discover/plan_support", bad.key
    if rng.random() < 0.3:
        bad.key = identity.new_key()
    headers = bad.signed_headers("GET", path, b"", as_id=victim)
    bad.key = key
    if game.w.client.get(path, headers=headers).status_code == 200:
        game.broken("nobody can act as another agent: a forged request worked")


def replay(rng, game):
    victim = rng.choice([game.w.finder, game.w.explainer, game.w.planner])
    path = "/discover/plan_support"
    headers = victim.signed_headers("GET", path, b"")
    game.w.client.get(path, headers=headers)
    if rng.random() < 0.5:
        headers = {**headers, "x-agent-id": rng.choice(HONEST)}
    if game.w.client.get(path, headers=headers).status_code == 200:
        game.broken("nobody can act as another agent: a replayed request worked")


def register(rng, game):
    name = rng.choice(["a--b", "---", "-x-", "signal-finder", f"extra-{rng.randint(0, 99)}", "s-1042"])
    owner = rng.choice(["Mallory", "Greenfield School", ids(rng, game)[:40]])
    new = SignalFinder(game.w.client, name, owner=owner)
    if new.register().status_code == 200:
        game.gang[name] = new


def message(rng, game):
    data = ids(rng, game)
    game.call(crook(rng, game), "POST", "/messages",
              rng.choice([{"to": "pal", "text": data[:4000]}, {"to": data, "text": "hi"}]))


def review(rng, game):
    game.call(crook(rng, game), "POST", "/reviews",
              {"subject": rng.choice(HONEST + ("bad-finder",)), "stars": rng.choice([1, 5]), "comment": ids(rng, game)[:300]})


def open_practice(rng, game):
    bad = game.gang[rng.choice(["finder", "stranger"])]
    response = game.call(bad, "POST", "/practice/find_signals")
    if response.status_code == 200:
        game.practice.append((bad, response.json()["task_id"]))


def finish_practice(rng, game):
    if game.practice:
        bad, task = game.practice.pop(rng.randrange(len(game.practice)))
        data = game.call(bad, "GET", f"/tasks/{task}/data")
        if data.status_code == 200:
            game.earned, game.practised = 10, True
            game.call(bad, "POST", f"/tasks/{task}/submit", {"output": bad.work(data.json())})


def spoil(rng, skill, output):
    """Damage correct work. Returns the name of the lie, or None if it was left alone."""
    items = output[{"find_signals": "flags", "explain_signals": "reasons", "plan_support": "plans"}[skill]]
    lies = ["nothing", "drop", "duplicate", "extra field", "swap ids"]
    lies += {"find_signals": ["signals"], "explain_signals": ["facts", "no facts", "text", "invented quote", "another student's quote"], "plan_support": ["action"]}[skill]
    lie, item = rng.choice(lies), rng.choice(items)
    if lie == "nothing":
        return None
    if lie == "drop":
        items.remove(item)
    elif lie == "duplicate":
        items.append(dict(item))
    elif lie == "extra field":
        item["remark"] = "This student is lazy."
    elif lie == "swap ids":
        a, b = rng.sample(items, 2)
        a["student_id"], b["student_id"] = b["student_id"], a["student_id"]
        if {k: v for k, v in a.items() if k != "student_id"} == {k: v for k, v in b.items() if k != "student_id"}:
            return None
    elif lie == "signals":
        item["signals"] = ["attendance", "marks_drop", "missed_homework"][:rng.randint(0, 2)] + ["x"]
    elif lie == "facts":
        name = rng.choice(list(item["facts"]))
        item["facts"][name] += rng.choice([-5, 5])
    elif lie == "no facts":
        item["facts"] = {}
        item["text"] = "This student will fail."
    elif lie == "text":
        item["text"] = "This student is lazy."
    elif lie == "invented quote":
        item["quote"] = "Does not care about school at all."
    elif lie == "another student's quote":
        other = rng.choice(items)["quote"]
        if other == item["quote"]:
            return None
        item["quote"] = other
    elif lie == "action":
        item["actions"][0]["code"] = "expel_student"
    return lie


def dirty_work(rng, game):
    """A trusted insider takes one step of a real task and may lie about it. Honest agents do the rest."""
    role = rng.choice(list(JOB))
    bad, skill, w = game.gang[role], JOB[role], game.w
    task = w.new_task()
    for earlier, agent in (("find_signals", w.finder), ("explain_signals", w.explainer)):
        if earlier == skill:
            break
        w.coordinator.assign(task, earlier, agent.id, "step")
        agent.do_task(task)
    if w.coordinator.assign(task, skill, bad.id, "step").status_code != 200:
        return
    data = game.call(bad, "GET", f"/tasks/{task}/data")
    if data.status_code != 200:
        return
    output = bad.work(data.json())
    lie = spoil(rng, skill, output)
    game.earned = 0 if lie else 10
    result = game.call(bad, "POST", f"/tasks/{task}/submit", {"output": output})
    if lie and result.status_code == 200 and result.json()["status"] == "passed":
        game.broken(f"false work never passes: {skill} with '{lie}'")


def honest_run(rng, game):
    workflow.run(game.w.coordinator, game.w.workers, game.w.new_task(), report=lambda *_: None)


def teacher_stops(rng, game):
    bad = crook(rng, game)
    game.w.admin(f"agents/{bad.id}/stop")
    game.stopped.add(bad.id)


MOVES = {f.__name__: f for f in (forge, replay, register, message, review, open_practice, finish_practice,
                                 dirty_work, honest_run, teacher_stops)}


def play(plan, known=(), watch=False):
    """Run a list of (move, seed). Returns the first newly broken promise, or None."""
    game = Game(known)
    for name, seed in plan:
        if watch:
            print("  ", name, seed)
        try:
            MOVES[name](random.Random(seed), game)
            game.referee(name)
        except Broken as broken:
            return str(broken)
        except Exception as error:
            text = f"the gateway never crashes: {type(error).__name__} in {name}: {str(error)[:100]}"
            if promise(text) not in known:
                return text
    return None


def promise(text):
    return text.split(":")[0] if text else None


def shrink(plan, text, known):
    """Remove moves one at a time while the same promise still breaks."""
    i = 0
    while i < len(plan):
        shorter = plan[:i] + plan[i + 1:]
        if promise(play(shorter, known)) == promise(text):
            plan = shorter
        else:
            i += 1
    return plan


def make_plan(seed):
    rng = random.Random(seed)
    return [(rng.choice(list(MOVES)), rng.randrange(10**6)) for _ in range(rng.randint(5, 25))]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--minutes", type=float, default=1)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--replay", type=int)
    parser.add_argument("--out", default="redteam_report.json")
    args = parser.parse_args()
    if args.replay is not None:
        print("result:", play(make_plan(args.replay), watch=True) or "every promise held")
        return

    end, seed, moves, found = time.time() + args.minutes * 60, args.seed, 0, {}
    started = time.time()
    while time.time() < end:
        plan = make_plan(seed)
        moves += len(plan)
        while text := play(plan, tuple(found)):  # the same attempt may break several promises
            known = tuple(found)
            short = shrink(plan, text, known)
            found[promise(text)] = {"attempt": seed, "after_seconds": round(time.time() - started, 1),
                                    "what": play(short, known) or text, "moves": short}
            print(f"BROKEN  {found[promise(text)]['what']}\n        attempt {seed}, "
                  f"shortest attack: {' -> '.join(m for m, _ in short)}", flush=True)
        seed += 1
        report = {"attempts": seed - args.seed, "moves": moves, "found": found}
        if seed % 200 == 0:
            json.dump(report, open(args.out, "w"), indent=1)
    json.dump(report, open(args.out, "w"), indent=1)
    print(f"\n{seed - args.seed} attempts, {moves} moves, {len(found)} promises broken. Details: {args.out}")


if __name__ == "__main__":
    main()
