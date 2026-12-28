"""Can the second opinion tell a sentence that explains a flag from one that does not?

    python -m evals.review     needs GEMINI_API_KEY in .env

Every sentence of every case in cases.csv is shown to the judge with its flags. A sentence counts as
right if it is one of the accepted ones. The labels were written by an AI (Claude), not by a person.
A failed call is left out and reported, never replaced by the keyword rule.
"""

import os
import time

from agents.gemini import GeminiQuoteJudge
from agents.workers import mentions, sentences
from run_demo import load_env

from .cases import load

BATCH, PAUSE = 10, 5  # seconds between calls, for the free tier's rate limit


def main() -> None:
    load_env()
    if not (key := os.environ.get("GEMINI_API_KEY")):
        raise SystemExit("put GEMINI_API_KEY in .env first")
    judge = GeminiQuoteJudge(key)
    items = [(row["group"], row["signals"], part, number in row["accepted"])
             for row in load() for number, part in enumerate(sentences(row["comment"]), 1)]
    verdicts, failed = {}, 0
    for start in range(0, len(items), BATCH):
        batch = items[start:start + BATCH]
        try:
            found = judge([(signals, part) for _, signals, part, _ in batch])
            verdicts.update({start + n: found[n] for n in range(len(batch)) if n in found})
        except Exception as error:
            failed += 1
            print(f"call failed: {type(error).__name__}")
        time.sleep(PAUSE)

    print(f"{len(verdicts)} of {len(items)} sentences judged, {failed} failed calls\n")
    rule = {n: mentions(part, signals) for n, (_, signals, part, _) in enumerate(items)}
    print("group         method    wrong sentences doubted    right sentences accepted")
    for group in (*dict.fromkeys(item[0] for item in items), "all"):
        for name, answers in (("Gemini", verdicts), ("keyword", rule)):
            chosen = [n for n in answers if group in ("all", items[n][0]) and n in verdicts]
            wrong = [n for n in chosen if not items[n][3]]
            right = [n for n in chosen if items[n][3]]
            print(f"{group:13} {name:9} {sum(not answers[n] for n in wrong):3} of {len(wrong):<18}"
                  f"{sum(answers[n] for n in right):3} of {len(right)}")


if __name__ == "__main__":
    main()
