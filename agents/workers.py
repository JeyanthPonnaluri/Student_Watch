"""The three honest workers.

Signal Finder deliberately has its own copy of the flag logic: the gateway re-runs the rules
independently, so an agent cannot pass by importing the checker's answer.
"""

import re

from gateway import policy

from .base import Agent

FACTS = {
    "attendance": ("attendance",),
    "marks_drop": ("previous_marks", "current_marks"),
    "missed_homework": ("missed_homework",),
}


class SignalFinder(Agent):
    skills = ["find_signals"]

    def work(self, data: dict) -> dict:
        flags = []
        for r in data.get("records", []):
            tests = {
                "attendance": r["attendance"] < policy.MIN_ATTENDANCE,
                "marks_drop": r["previous_marks"] - r["current_marks"] >= policy.MARKS_DROP,
                "missed_homework": r["missed_homework"] >= policy.MISSED_HOMEWORK,
            }
            if found := [name for name, true in tests.items() if true]:
                flags.append({"student_id": r["student_id"], "signals": found})
        return {"flags": flags}


KEYWORDS = {
    "attendance": ("class", "classes", "absent", "attendance", "late", "bus", "morning"),
    "marks_drop": ("test", "exam", "marks", "confused", "unsure", "difficult", "hard"),
    "missed_homework": ("homework", "handed", "assignment"),
}


def sentences(comment: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s+", comment.strip())


def keyword_quote(comment: str, signals: list[str]) -> str:
    """The sentence that mentions the most words linked to the flag; the first one if none does."""
    words = [w for s in signals for w in KEYWORDS[s]]
    # Whole words only: "late" must not match "lately".
    return max(sentences(comment), key=lambda part: len(set(words) & set(re.findall(r"[a-z]+", part.lower()))))


def without(comment: str, rejected: str | None) -> str:
    """The comment minus a questioned sentence, unless that would leave nothing."""
    rest = [part for part in sentences(comment) if part != rejected]
    return " ".join(rest) or comment


class ReasonChecker(Agent):
    """Picks the facts and a teacher's quote behind each flag. The gateway checks both."""

    skills = ["explain_signals"]
    picker = None  # e.g. agents.gemini.GeminiQuotePicker
    source = "keyword rule"

    def work(self, data: dict) -> dict:
        records = data.get("records", [])
        picked, self.source = {}, "keyword rule"
        # On a rewrite, only the questioned quotes are chosen again, without the questioned sentence.
        comments = {n: without(r["teacher_comment"], r.get("rejected"))
                    for n, r in enumerate(records) if "keep" not in r}
        if self.picker and comments:
            try:
                numbers = list(comments)
                found = self.picker([(records[n]["signals"], comments[n]) for n in numbers])
                picked = {numbers[i]: quote for i, quote in found.items() if 0 <= i < len(numbers)}
                self.source = "model"
            except Exception as error:  # an outage or odd reply must not stop the task
                self.source = f"keyword rule (model failed: {type(error).__name__})"
        reasons, replaced = [], 0
        for number, r in enumerate(records):
            quote = r.get("keep") or picked.get(number)
            # Use the model's choice only if it really is a sentence from this comment.
            if "keep" not in r and quote not in sentences(comments[number]):
                replaced += self.source == "model"
                quote = keyword_quote(comments[number], r["signals"])
            reasons.append({"student_id": r["student_id"], "signals": r["signals"], "quote": quote,
                            "facts": {name: r[name] for s in r["signals"] for name in FACTS[s]}})
        if replaced:
            self.source = f"model, with the keyword rule for {replaced} of {len(comments)}"
        return {"reasons": reasons}


class SupportPlanner(Agent):
    """Uses a language model when given one, and published defaults whenever that fails."""

    skills = ["plan_support"]
    writer = None  # e.g. agents.gemini.GeminiWriter
    source = "rules"

    def work(self, data: dict) -> dict:
        flags = data.get("flags", [])
        drafts, self.source = {}, "rules"
        if self.writer and flags:
            try:
                drafts = self.writer([f["signals"] for f in flags])
                self.source = "model"
            except Exception as error:  # an outage or odd reply must not stop the task
                self.source = f"rules (model failed: {type(error).__name__})"
        plans = [self._plan(f, drafts.get(n)) for n, f in enumerate(flags)]
        if self.source == "model" and (rejected := sum(not used for _, used in plans)):
            self.source = f"model, with rules for {rejected} of {len(plans)} rejected answers"
        return {"plans": [plan for plan, _ in plans]}

    def _plan(self, flag: dict, draft: dict | None) -> tuple[dict, bool]:
        """Accept a draft only if it stays inside the approved actions."""
        signals = flag["signals"]
        try:
            actions = [{"signal": a["signal"], "code": a["code"]} for a in draft["actions"]]
            note = str(draft["note"])[:200]
            valid = (sorted(a["signal"] for a in actions) == sorted(signals)
                     and all(a["code"] in policy.APPROVED_ACTIONS[a["signal"]] for a in actions)
                     and not any(c.isdigit() for c in note))
        except (KeyError, TypeError):
            valid = False
        if not valid:
            actions = [{"signal": s, "code": policy.APPROVED_ACTIONS[s][0]} for s in signals]
            note = "Review progress together in two weeks."
        return {"student_id": flag["student_id"], "actions": actions, "note": note}, valid


class QuoteReviewer(Agent):
    """A second opinion from another owner: does each quote actually explain its flag?"""

    skills = ["check_quotes"]
    judge = None  # e.g. agents.gemini.GeminiQuoteJudge
    source = "keyword rule"

    def work(self, data: dict) -> dict:
        records = data.get("records", [])
        verdicts, self.source = {}, "keyword rule"
        if self.judge and records:
            try:
                verdicts = self.judge([(r["signals"], r["quote"]) for r in records])
                self.source = "model"
            except Exception as error:  # an outage or odd reply must not stop the task
                self.source = f"keyword rule (model failed: {type(error).__name__})"
        return {"doubts": [r["student_id"] for n, r in enumerate(records)
                           if not verdicts.get(n, mentions(r["quote"], r["signals"]))]}


def mentions(sentence: str, signals: list[str]) -> bool:
    """Whether the sentence uses any word linked to the flag."""
    return bool({w for s in signals for w in KEYWORDS[s]} & set(re.findall(r"[a-z]+", sentence.lower())))


class Coordinator(Agent):
    """Picks partners and hands out work. It never receives student data."""

    skills = ["coordinate"]

    def discover(self, skill: str) -> list[dict]:
        """Eligible partners, best first. Empty if the gateway refuses, e.g. after a stop."""
        response = self.call("GET", f"/discover/{skill}")
        return response.json() if response.status_code == 200 else []

    def passed_over(self, skill: str, eligible: list[dict]) -> str:
        """Say why the other agents with this skill were not offered."""
        offered = {a["id"] for a in eligible}
        notes = []
        for a in self.client.get("/agents").json():
            if skill not in a["skills"] or a["id"] in offered:
                continue
            why = ("not approved" if not a["approved"] else a["status"] if a["status"] != "active"
                   else "not independent of the work, or already tried" if a["data_access"][skill] == "records"
                   else f"score {a['scores'][skill]}, owner allows {a['owner_allows']}")
            notes.append(f"{a['id']} ({why})")
        return ", ".join(notes)

    def needs_revision(self, task_id: int) -> bool:
        response = self.call("GET", f"/tasks/{task_id}/revision")
        return response.status_code == 200 and response.json()["needed"]

    def assign(self, task_id: int, skill: str, agent_id: str, reason: str):
        return self.call("POST", f"/tasks/{task_id}/assign",
                         {"skill": skill, "agent_id": agent_id, "reason": reason})
