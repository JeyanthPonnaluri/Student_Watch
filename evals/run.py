"""How often does each method pick the sentence that was labelled right?

The current labels were written by an AI (Claude), not by a person.

    python -m evals.run        needs GEMINI_API_KEY in .env, and every case labelled and committed

Compares Gemini with the project's keyword rule, always taking the first sentence, and chance.
Unlike the app, nothing here falls back: a failed Gemini call is counted as failed.
"""

import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import httpx

from agents.gemini import GeminiQuotePicker
from agents.workers import keyword_quote, sentences

from .cases import PATH, load

HERE = Path(__file__).parent
RUNS, BATCH, WAITS = 3, 5, (10, 30, 60)  # batches of 5, as in the demo; waits between retries
PAUSE = 5  # seconds between calls, for the free tier's rate limit


def ask(picker, batch: list[dict], waits=WAITS) -> tuple[dict, str]:
    """Return ({case id: quote}, error). Retries only when Gemini is busy or unreachable."""
    for wait in (*waits, None):
        try:
            found = picker([(row["signals"], row["comment"]) for row in batch])
            return {row["id"]: found.get(n) for n, row in enumerate(batch)}, ""
        except httpx.HTTPError as problem:
            code = problem.response.status_code if isinstance(problem, httpx.HTTPStatusError) else None
            error = f"HTTP {code}" if code else type(problem).__name__
            if wait is None or code not in (None, 429, 500, 503):
                return {}, error
            time.sleep(wait)
        except (KeyError, TypeError, ValueError, IndexError) as problem:
            return {}, f"unreadable reply ({type(problem).__name__})"


def judge(row: dict, quote: str | None) -> str:
    """right, wrong, or invalid (not a sentence of this comment: the gateway would refuse it)."""
    parts = sentences(row["comment"])
    if quote not in parts:
        return "invalid"
    return "right" if parts.index(quote) + 1 in row["accepted"] else "wrong"


def run_gemini(picker, rows: list[dict], runs=RUNS, waits=WAITS, pause=PAUSE) -> tuple[list[dict], list[float], list[str]]:
    """One {case id: {quote, verdict}} per run, plus seconds per successful call and any errors."""
    answers, seconds, errors = [], [], []
    for run in range(runs):
        order = rows[:]
        random.Random(run).shuffle(order)  # a different mix of neighbours each time
        result = {}
        for start in range(0, len(order), BATCH):
            batch = order[start:start + BATCH]
            began = time.time()
            quotes, error = ask(picker, batch, waits)
            if error:
                errors.append(error)
            else:
                seconds.append(time.time() - began)
            for row in batch:
                quote = quotes.get(row["id"])
                result[row["id"]] = {"quote": quote, "verdict": "failed" if error else judge(row, quote)}
            print(f"run {run + 1}: {min(start + BATCH, len(order))}/{len(order)} {error}", flush=True)
            time.sleep(pause)
        answers.append(result)
    return answers, seconds, errors


def report(rows: list[dict], answers: list[dict], seconds: list[float], errors: list[str], model: str) -> str:
    groups = list(dict.fromkeys(row["group"] for row in rows))
    lines = [f"# Quote test: {model}", "",
             f"{len(rows)} made-up cases. **Written and labelled by an AI (Claude), not by a person**, so this shows",
             "whether Gemini agrees with another AI, not with a teacher. Small test, not proof.",
             "Groups differ on purpose, so there is no overall score. `no_keyword` was written to be hard for",
             "the keyword rule.", "",
             f"| Group | Cases | Gemini, {len(answers)} runs | Keyword rule | First sentence | Chance |",
             "|---|---|---|---|---|---|"]
    for group in groups:
        mine = [row for row in rows if row["group"] == group]
        cells = []
        for run in answers:
            verdicts = [run[row["id"]]["verdict"] for row in mine]
            answered = len(verdicts) - verdicts.count("failed")
            cells.append(f"{verdicts.count('right')}/{answered}")
        rule = sum(judge(r, keyword_quote(r["comment"], r["signals"])) == "right" for r in mine)
        first = sum(1 in r["accepted"] for r in mine)
        chance = sum(len(r["accepted"]) / len(sentences(r["comment"])) for r in mine)
        lines.append(f"| {group} | {len(mine)} | {', '.join(cells)} | {rule}/{len(mine)} | "
                     f"{first}/{len(mine)} | {chance:.1f}/{len(mine)} |")

    every = [run[row["id"]] for run in answers for row in rows]
    complete = [row for row in rows if all(run[row["id"]]["verdict"] != "failed" for run in answers)]
    same = sum(len({run[row["id"]]["quote"] for run in answers}) == 1 for row in complete)
    lines += ["", f"- Same answer in every run: {same} of {len(complete)} cases answered every time",
              f"- Quotes that were not a sentence from the comment: {sum(a['verdict'] == 'invalid' for a in every)}"
              f" of {len(every)} (the gateway would refuse these)",
              f"- Answers lost to failed calls: {sum(a['verdict'] == 'failed' for a in every)} of {len(every)}"
              + (f" ({', '.join(sorted(set(errors)))})" if errors else "")]
    if seconds:
        lines.append(f"- Typical time per call of up to {BATCH} cases, retries included: "
                     f"{sorted(seconds)[len(seconds) // 2]:.1f} s")

    lines += ["", "## Every mistake", ""]
    for row in rows:
        misses = [run[row["id"]] for run in answers if run[row["id"]]["verdict"] in ("wrong", "invalid")]
        if misses:
            parts = sentences(row["comment"])
            lines += [f"**{row['id']}** ({row['group']}), flag: {' and '.join(row['signals'])}, "
                      f"missed in {len(misses)} of {len(answers)} runs",
                      f"- AI label: {' / '.join(parts[n - 1] for n in row['accepted'])}",
                      f"- Gemini: {' / '.join(sorted({str(m['quote']) for m in misses}))}", ""]
    if lines[-2] == "## Every mistake":
        lines.append("None.")
    return "\n".join(lines).rstrip() + "\n"


def committed(path: Path) -> bool:
    """Labels must be in Git before the AI runs, so the history shows which came first."""
    git = ["git", "-C", str(path.parent)]
    tracked = subprocess.run([*git, "ls-files", "--error-unmatch", path.name], capture_output=True).returncode == 0
    return tracked and not subprocess.run([*git, "status", "--porcelain", path.name], capture_output=True, text=True).stdout


def main() -> None:
    from run_demo import load_env

    load_env()
    rows = load()
    if missing := [row["id"] for row in rows if not row["accepted"]]:
        sys.exit(f"Label these first with python -m evals.label: {', '.join(missing)}")
    if not committed(PATH):
        sys.exit("Commit evals/cases.csv first, so the history shows the labels came before the answers.")
    if not (key := os.environ.get("GEMINI_API_KEY")):
        sys.exit("Put GEMINI_API_KEY in .env first.")
    picker = GeminiQuotePicker(key)
    picker.models = picker.models[:1]  # test one model, without the app's backup
    answers, seconds, errors = run_gemini(picker, rows)
    (HERE / "answers.json").write_text(json.dumps({"model": picker.models[0], "runs": answers}, indent=1) + "\n")
    text = report(rows, answers, seconds, errors, picker.models[0])
    (HERE / "RESULTS.md").write_text(text)
    print("\n" + text)


if __name__ == "__main__":
    main()
