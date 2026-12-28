"""Two harder questions than "can the judge read an easy sentence".

    python -m evals.pipeline     needs GEMINI_API_KEY in .env; takes several minutes

1. Hard cases (hard.csv): negations, trap words, indirect evidence, the wrong flag, and
   instructions aimed at the judge itself.
2. The whole pipeline on cases.csv: how often does a quote that does not explain the flag reach the
   teacher without a warning? Measured for the picker alone, with the second opinion, and with the
   one rewrite that follows a doubt.

An AI (Claude) wrote all the cases and labels; hard.csv was committed before it was run.
Failed calls are left out and counted, never replaced by the keyword rule. Raw answers are saved.
"""

import csv
import json
import os
import time
from pathlib import Path

from agents.gemini import GeminiQuoteJudge, GeminiQuotePicker
from agents.workers import mentions, sentences, without
from run_demo import load_env

from .cases import load

HERE = Path(__file__).parent
RUNS, BATCH, PAUSE = 3, 5, 5  # batches of 5, as in the demo; seconds between calls for the free tier


def interval(hits: int, total: int) -> str:
    """95% Wilson interval, which stays sensible near 0% and 100%."""
    if not total:
        return "-"
    z, p = 1.96, hits / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    spread = z / (1 + z * z / total) * (p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5
    return f"{hits}/{total} ({max(0, centre - spread):.0%} to {min(1, centre + spread):.0%})"


def in_batches(model, items: list, failures: list) -> dict:
    """{position: answer} for every item whose call succeeded."""
    answers = {}
    for start in range(0, len(items), BATCH):
        batch = items[start:start + BATCH]
        try:
            found = model(batch)
            answers.update({start + n: found[n] for n in range(len(batch)) if n in found})
        except Exception as error:
            failures.append(type(error).__name__)
        time.sleep(PAUSE)
    return answers


def hard_cases(judge, failures: list) -> list[dict]:
    with open(HERE / "hard.csv", newline="") as file:
        rows = list(csv.DictReader(file))
    items = [(row["signals"].split(), row["sentence"]) for row in rows]
    runs = [in_batches(judge, items, failures) for _ in range(RUNS)]
    print("1. Hard cases: judged correctly, all runs together")
    groups = dict.fromkeys(row["group"] for row in rows)
    for group in (*groups, "all"):
        chosen = [n for n, row in enumerate(rows) if group in ("all", row["group"])]
        truth = {n: rows[n]["supports"] == "yes" for n in chosen}
        model = [run[n] == truth[n] for run in runs for n in chosen if n in run]
        rule = [mentions(items[n][1], items[n][0]) == truth[n] for n in chosen]
        print(f"   {group:13} Gemini {interval(sum(model), len(model)):22} keyword {sum(rule)}/{len(rule)}")
    return [{"case": row["case_id"], "answers": [run.get(n) for run in runs]} for n, row in enumerate(rows)]


def whole_pipeline(picker, judge, failures: list) -> list[dict]:
    rows, records = load(), []
    for run in range(RUNS):
        first = in_batches(picker, [(r["signals"], r["comment"]) for r in rows], failures)
        # Only answers the gateway would accept go on: a real sentence from that comment.
        known = [n for n in first if first[n] in sentences(rows[n]["comment"])]
        verdict = in_batches(judge, [(rows[n]["signals"], first[n]) for n in known], failures)
        judged = {known[i]: ok for i, ok in verdict.items()}
        doubted = [n for n, ok in judged.items() if not ok]
        again = in_batches(picker, [(rows[n]["signals"], without(rows[n]["comment"], first[n])) for n in doubted],
                           failures)
        rewritten = [n for i, n in enumerate(doubted)
                     if i in again and again[i] in sentences(rows[n]["comment"])]
        second = {n: again[doubted.index(n)] for n in rewritten}
        verdict = in_batches(judge, [(rows[n]["signals"], second[n]) for n in rewritten], failures)
        rejudged = {rewritten[i]: ok for i, ok in verdict.items()}

        for n, ok in judged.items():
            # As in the app: the rewrite is used only if the judge accepts it.
            row, final = rows[n], second[n] if rejudged.get(n) else first[n]
            right = lambda quote: sentences(row["comment"]).index(quote) + 1 in row["accepted"]
            records.append({"run": run, "case": row["id"], "group": row["group"], "first": first[n],
                            "doubted": not ok, "final": final, "rewrite": second.get(n), "rewrite_accepted": rejudged.get(n),
                            "warned": not (ok or rejudged.get(n, False)),
                            "first_right": right(first[n]), "final_right": right(final)})

    print("\n2. Whole pipeline: a wrong quote reaching the teacher with no warning")
    print(f"   {'group':13} {'picker alone':22} {'+ second opinion':22} + one rewrite")
    for group in (*dict.fromkeys(row["group"] for row in rows), "all"):
        chosen = [r for r in records if group in ("all", r["group"])]
        alone = sum(not r["first_right"] for r in chosen)
        opinion = sum(not r["first_right"] and not r["doubted"] for r in chosen)
        rewrite = sum(not r["final_right"] and not r["warned"] for r in chosen)
        print(f"   {group:13} {interval(alone, len(chosen)):22} {interval(opinion, len(chosen)):22} "
              f"{interval(rewrite, len(chosen))}")
    false_alarms = [r for r in records if r["first_right"]]
    print(f"\n   right first answers doubted (false alarms): "
          f"{interval(sum(r['doubted'] for r in false_alarms), len(false_alarms))}")
    print(f"   right quote after all steps: {interval(sum(r['final_right'] for r in records), len(records))}"
          f"  (picker alone: {sum(r['first_right'] for r in records)})")
    return records


def main() -> None:
    load_env()
    if not (key := os.environ.get("GEMINI_API_KEY")):
        raise SystemExit("put GEMINI_API_KEY in .env first")
    picker, judge, failures = GeminiQuotePicker(key), GeminiQuoteJudge(key), []
    saved = {"hard": hard_cases(judge, failures), "pipeline": whole_pipeline(picker, judge, failures)}
    saved["failed_calls"] = failures
    print(f"\nfailed calls: {len(failures)} {sorted(set(failures))}")
    (HERE / "pipeline.json").write_text(json.dumps(saved, indent=1))


if __name__ == "__main__":
    main()
