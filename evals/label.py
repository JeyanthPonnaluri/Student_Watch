"""Label the cases by hand, before any AI answer has been seen.

    python -m evals.label      press Enter on an empty line to skip a case, q to stop; run again to carry on

Cases come in a mixed order and their group is hidden, so that it cannot sway the label.
"""

import random

from agents.workers import sentences

from .cases import load, save


def parse(text: str, count: int) -> list[int] | None:
    """'2' or '1 3' -> sentence numbers, or None if any of them does not exist."""
    try:
        numbers = sorted({int(part) for part in text.replace("|", " ").replace(",", " ").split()})
    except ValueError:
        return None
    return numbers if numbers and 1 <= numbers[0] and numbers[-1] <= count else None


def main() -> None:
    rows = load()
    todo = [r for r in rows if not r["accepted"]]
    random.Random(1).shuffle(todo)
    print("Which sentence best explains the flag? Type its number, or several if more than one is right.\n")
    for done, row in enumerate(todo):
        parts = sentences(row["comment"])
        print(f"[{len(todo) - done} left]  Flag: {' and '.join(row['signals']).replace('_', ' ')}")
        for number, part in enumerate(parts, 1):
            print(f"   {number}. {part}")
        while True:
            text = input("> ").strip().lower()
            if text in ("", "q"):
                break
            if numbers := parse(text, len(parts)):
                row["accepted"] = numbers
                save(rows)  # after every answer, so nothing is lost
                break
            print(f"  Type numbers from 1 to {len(parts)}.")
        if text == "q":
            break
        print()
    print(f"{sum(bool(r['accepted']) for r in rows)} of {len(rows)} labelled.")


if __name__ == "__main__":
    main()
