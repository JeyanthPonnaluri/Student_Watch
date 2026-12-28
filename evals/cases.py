"""Reads and writes cases.csv."""

import csv
from pathlib import Path

PATH = Path(__file__).with_name("cases.csv")
FIELDS = ("case_id", "group", "signals", "comment", "accepted_sentences")


def load(path: Path = PATH) -> list[dict]:
    with open(path, newline="") as handle:
        return [{"id": r["case_id"], "group": r["group"], "comment": r["comment"],
                 "signals": r["signals"].split("|"),
                 "accepted": [int(n) for n in (r["accepted_sentences"] or "").split("|") if n.strip()]}
                for r in csv.DictReader(handle)]


def save(rows: list[dict], path: Path = PATH) -> None:
    with open(path, "w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(FIELDS)
        for r in rows:
            writer.writerow([r["id"], r["group"], "|".join(r["signals"]), r["comment"],
                             "|".join(map(str, r["accepted"]))])
