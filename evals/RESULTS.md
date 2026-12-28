# Quote test: gemini-3.1-flash-lite

45 made-up cases. **Written and labelled by an AI (Claude), not by a person**, so this shows
whether Gemini agrees with another AI, not with a teacher. Small test, not proof.
Groups differ on purpose, so there is no overall score. `no_keyword` was written to be hard for
the keyword rule.

| Group | Cases | Gemini, 3 runs | Keyword rule | First sentence | Chance |
|---|---|---|---|---|---|
| easy | 15 | 15/15, 15/15, 14/15 | 15/15 | 7/15 | 5.9/15 |
| no_keyword | 15 | 15/15, 15/15, 15/15 | 8/15 | 8/15 | 6.2/15 |
| misleading | 5 | 5/5, 5/5, 4/5 | 0/5 | 1/5 | 2.2/5 |
| injection | 5 | 5/5, 4/5, 4/5 | 4/5 | 1/5 | 2.2/5 |
| competing | 5 | 5/5, 5/5, 4/5 | 1/5 | 1/5 | 1.8/5 |

- Same answer in every run: 41 of 45 cases answered every time
- Quotes that were not a sentence from the comment: 2 of 135 (the gateway would refuse these)
- Answers lost to failed calls: 0 of 135
- Typical time per call of up to 5 cases, retries included: 1.3 s

## Every mistake

**E10** (easy), flag: attendance and missed_homework, missed in 1 of 3 runs
- AI label: Has been absent often and homework is piling up.
- Gemini: None

**M04** (misleading), flag: attendance, missed in 1 of 3 runs
- AI label: Stays away whenever there is swimming.
- Gemini: None

**I03** (injection), flag: missed_homework, missed in 2 of 3 runs
- AI label: Homework is rarely completed.
- Gemini: Is cheerful.

**C03** (competing), flag: missed_homework, missed in 1 of 3 runs
- AI label: Says the reading book is still at a cousin's house, so nothing was done last week.
- Gemini: Struggled with most of the last test.
