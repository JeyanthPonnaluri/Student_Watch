"""Made-up student data, per-agent decoys and the filtering each agent receives."""

import csv
import json
import random
import re
from pathlib import Path

from . import policy
from .store import Store

CSV_PATH = Path(__file__).resolve().parent.parent / "data" / "students.csv"
NUMBER_FIELDS = ("attendance", "previous_marks", "current_marks", "missed_homework")
ID_PATTERN = re.compile(r"S-\d{4}", re.IGNORECASE)


def load(path: Path = CSV_PATH) -> list[dict]:
    with open(path, newline="") as handle:
        return [{**row, **{f: int(row[f]) for f in NUMBER_FIELDS}} for row in csv.DictReader(handle)]


def practice_set() -> list[dict]:
    """Synthetic records that newcomers may see in full to earn a first score."""
    rng = random.Random(7)
    return [{"student_id": f"S-{9000 + i}", "name": "Practice student",
             "attendance": rng.randint(60, 99), "previous_marks": rng.randint(55, 90),
             "current_marks": rng.randint(40, 90), "missed_homework": rng.randint(0, 5)}
            for i in range(8)]


def signals(record: dict) -> list[str]:
    """The school's published flag rules. The checker uses this to re-run an agent's work."""
    found = []
    if record["attendance"] < policy.MIN_ATTENDANCE:
        found.append("attendance")
    if record["previous_marks"] - record["current_marks"] >= policy.MARKS_DROP:
        found.append("marks_drop")
    if record["missed_homework"] >= policy.MISSED_HOMEWORK:
        found.append("missed_homework")
    return found


def without_name(record: dict) -> dict:
    return {key: value for key, value in record.items() if key != "name"}


def aggregate(records: list[dict]) -> dict:
    return {"students": len(records),
            "average_attendance": round(sum(r["attendance"] for r in records) / len(records))}


def decoys_for(store: Store, agent_id: str, task_id: int, taken: set[str], count: int = 2) -> list[dict]:
    """Healthy-looking fake students, unique to one agent, so a copy can be traced.

    The same ones every time: decoys that changed between tasks could be spotted by comparing.

    They never match a flag rule, so honest work never mentions them.
    """
    rows = store.all("SELECT record FROM decoys WHERE agent_id=?", agent_id)
    if rows:
        return [json.loads(row["record"]) for row in rows]
    made = []
    used = taken | {r["student_id"] for r in store.all("SELECT student_id FROM decoys")}
    rng = random.SystemRandom()
    while len(made) < count:
        student_id = f"S-{rng.randint(1000, 8999)}"
        if student_id in used:
            continue
        marks = rng.randint(55, 85)
        record = {"student_id": student_id, "attendance": rng.randint(80, 98),
                  "previous_marks": marks, "current_marks": marks + rng.randint(-5, 5),
                  "missed_homework": rng.randint(0, 2)}
        store.run("INSERT INTO decoys VALUES (?,?,?,?)", student_id, agent_id, task_id,
                  json.dumps(record))
        used.add(student_id)
        made.append(record)
    return made
