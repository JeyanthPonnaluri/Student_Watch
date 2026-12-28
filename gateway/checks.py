"""Re-check an agent's output from the source data. An empty list means it passed."""

import re

from . import policy
from .students import signals


FACTS = {"attendance": ("attendance",), "marks_drop": ("previous_marks", "current_marks"),
         "missed_homework": ("missed_homework",)}
WORDS = {"attendance": "attendance is {attendance}%",
         "marks_drop": "marks went from {previous_marks} to {current_marks}",
         "missed_homework": "{missed_homework} homework tasks were missed"}


def sentence(signals_found: list[str], facts: dict) -> str:
    """Written by the gateway from checked facts, so no agent can word what the teacher reads."""
    return "May need support: " + " and ".join(WORDS[s].format(**facts) for s in signals_found) + "."


def is_quote(quote, comment: str) -> bool:
    """True for one or more whole, consecutive sentences of this comment, of three words or more.

    Whole sentences, so that words such as "not" cannot be cut off to reverse the meaning.
    """
    parts = re.split(r"(?<=[.!?])\s+", comment.strip())
    runs = {" ".join(parts[a:b]) for a in range(len(parts)) for b in range(a + 1, len(parts) + 1)}
    return isinstance(quote, str) and quote in runs and len(quote.split()) >= 3


def _only(item: dict, *fields: str) -> list[str]:
    """Unchecked extra fields could carry false claims or student data, so they fail the work."""
    return [f"unexpected field: {name[:20]}" for name in sorted(set(item) - set(fields))]


def expected_flags(records: list[dict]) -> dict[str, list[str]]:
    return {r["student_id"]: signals(r) for r in records if signals(r)}


def _by_student(items: list[dict], expected: dict, what: str) -> tuple[dict, list[str]]:
    """Require exactly one entry for every flagged student."""
    ids = [item["student_id"] for item in items]
    problems = []
    if missing := sorted(set(expected) - set(ids)):
        problems.append(f"{what} missing for {', '.join(missing)}")
    if extra := sorted(set(ids) - set(expected)):
        problems.append(f"{what} for students who were not flagged: {', '.join(extra)}")
    if len(ids) != len(set(ids)):
        problems.append(f"duplicate {what} entries")
    return {item["student_id"]: item for item in items if item["student_id"] in expected}, problems


def find_signals(output: dict, records: list[dict]) -> list[str]:
    expected = expected_flags(records)
    found, problems = _by_student(output["flags"], expected, "flag")
    problems += _only(output, "flags")
    for student_id, item in found.items():
        problems += _only(item, "student_id", "signals")
        if sorted(item["signals"]) != sorted(expected[student_id]):
            problems.append(f"wrong signals for {student_id}")
    return problems


def explain_signals(output: dict, records: list[dict]) -> list[str]:
    source = {r["student_id"]: r for r in records}
    expected = expected_flags(records)
    found, problems = _by_student(output["reasons"], expected, "reason")
    problems += _only(output, "reasons")
    for student_id, item in found.items():
        problems += _only(item, "student_id", "signals", "facts", "quote")
        if not is_quote(item.get("quote"), source[student_id]["teacher_comment"]):
            problems.append(f"quote is not from this student's comment: {student_id}")
        if sorted(item["signals"]) != sorted(expected[student_id]):
            problems.append(f"wrong signals for {student_id}")
        # Exactly the facts behind this student's signals, each with its true value.
        needed = {name: source[student_id][name] for s in expected[student_id] for name in FACTS[s]}
        if item["facts"] != needed:
            problems.append(f"facts do not match the data for {student_id}")
    return problems


def plan_support(output: dict, records: list[dict]) -> list[str]:
    expected = expected_flags(records)
    found, problems = _by_student(output["plans"], expected, "plan")
    problems += _only(output, "plans")
    for student_id, item in found.items():
        problems += _only(item, "student_id", "actions", "note")
        covered = [action["signal"] for action in item["actions"]]
        if sorted(covered) != sorted(expected[student_id]):
            problems.append(f"actions do not match the signals for {student_id}")
        for action in item["actions"]:
            problems += _only(action, "signal", "code")
            if action["code"] not in policy.APPROVED_ACTIONS.get(action["signal"], ()):
                problems.append(f"unapproved action for {student_id}")
        note = item.get("note", "")
        if not isinstance(note, str) or len(note) > 200 or re.search(r"\d", note):
            problems.append(f"note must be short text without numbers for {student_id}")
    return problems


def check_quotes(output: dict, records: list[dict]) -> list[str]:
    """Only the shape can be checked: which flagged students' quotes are doubted, and nothing else."""
    doubts = output["doubts"]
    problems = _only(output, "doubts")
    if not isinstance(doubts, list) or len(doubts) != len(set(doubts)) or set(doubts) - set(expected_flags(records)):
        problems.append("doubts must list flagged students, each once")
    return problems


CHECKERS = {"find_signals": find_signals, "explain_signals": explain_signals,
            "plan_support": plan_support, "check_quotes": check_quotes}


def run(skill: str, output: dict, records: list[dict]) -> list[str]:
    try:
        return CHECKERS[skill](output, records)
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        return [f"malformed output ({type(error).__name__})"]
