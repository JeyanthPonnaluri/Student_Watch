# StudentWatch: review handoff (27 Dec 2026, about 21:15 IST)

## Your job
Review this hackathon entry as a strict judge and a senior engineer. Find bugs, security holes,
weak design and anything a judge would question. Report findings ranked by severity, each with how
to reproduce it. Do not change code unless asked.

Do **not** open, print or copy `.env` (it holds real keys). Do not run anything with `--supabase`:
it drops and recreates this project's tables.

## The brief
Dumroo Hackathon 2, Problem 2, "Social Network for AI Agents". Deadline 28 Dec 2026, 7:00 PM IST.
The full text is in `../Dumroo-Hackathon-2-AI-Agent-Network.pdf`.

- Build: agent profiles (skills, owner, permissions), discovery without a person choosing, three
  agents completing one task, reputation that is hard to cheat, human view and stop control.
- Survive: impersonation, fake reviews, bad work. Judges run each attack themselves.
- Submit: working code with setup, a short demo, and one page (design, attack results, what was left
  out and why, AI log).
- Points: teamwork and discovery 25, trust and safety 25, code quality 20, original thinking 15,
  demo and explanation 15. Finalists explain and modify the code live.
- Rules: test data only, no contacting people or posting publicly, no secrets in the submission.
- "A smaller system that works beats a bigger one that doesn't." An honestly reported failure
  scores better than a hidden one.

## What it does
A teacher asks who may need support. A coordinator picks an agent for each step: one flags students
by fixed rules, one explains why, one suggests help. Code re-checks every step. The teacher approves
or rejects. All students are made up.

    teacher -> coordinator (LangGraph: find -> explain -> plan)
                    |
               GATEWAY: signature, permission, score, leak check, log, stop
                    |
      signal-finder -> reason-checker -> support-planner -> teacher approves

- **Identity:** Ed25519 signature over agent id, method, path, time, nonce and body hash.
- **Access:** the lower of what the school grants and what the score has earned (40 or more).
  Agents never receive student names.
- **Trust, per skill:** passed work +10; failed work -25 and always below 40; impersonation -30;
  data leak -50 and frozen. Reviews are stored but never counted.
- **Discovery:** eligible agents ranked by score; the log says who else was considered and why not.
- **Newcomers:** earn up to 40 on synthetic practice data.
- **Bonus:** decoy student records, unique per agent and task, trace a leaked copy. Any student id
  in a message or review is also blocked.
- **AI model:** Gemini only chooses among approved actions and writes a note for the teacher. It
  receives signal names only. Falls back to rules. Flags are **not** decided by AI.

## Where things are
| Path | Contents |
|---|---|
| `gateway/` | `app.py` routes, `auth.py`, `identity.py`, `trust.py`, `checks.py`, `students.py` (decoys), `policy.py` (all numbers), `store.py` (SQLite), `postgres.py` (Supabase) |
| `agents/` | `base.py` signing client, `workers.py`, `workflow.py`, `gemini.py` |
| `attacks/` | one script per attack, plus `insider_leak.py` |
| `dashboard/index.html` | teacher view |
| `tests/` | 23 tests |
| `world.py`, `run_demo.py` | setup and demo |

## Run it
    source .venv/bin/activate
    pytest
    python run_demo.py --serve --pause 8      # open the link it prints, then press Enter
    python -m attacks.impersonation           # also fake_reviews, bad_work, insider_leak

With a Gemini key in `.env`, `run_demo.py` calls Gemini. Tests and attacks never do.

## Verified so far
| Check | Result |
|---|---|
| Tests (local SQLite) | 23 pass |
| Impersonation: forged, replayed, re-registered | 401, 401, 409; attacker 50 to 20 |
| Fake reviews: five extra accounts | not counted; 20 to 20 |
| Bad work: a student dropped | rejected, honest agent finishes; 70 to 39 |
| Insider leak | blocked, two agents frozen; 90 to 40 |
| Dashboard clicked through in a headless browser | 12 checks passed (before the last security fix, which did not touch the page) |
| Supabase: task, approval, four attacks | passed (before the last security fix) |

## Fixed just before this handoff
- The agent id was not signed, so a captured message could be relabelled to get its honest sender
  penalised for impersonation. Each re-send of a forgery was also penalised again.
- Student ids could be placed in review comments or a message's recipient field.

## Known weaknesses (check these, and look for more)
- The checker applies the same published rules as the agents, so it proves consistency, not judgment.
- All agents run in one process; "network" means signed HTTP to one gateway.
- Backup agents run the same code as the first choice; only owner and history differ.
- Practice data is fixed, so a newcomer could hard-code answers to reach 40.
- Leak detection misses rewritten or encoded ids. Extra unknown fields in submitted work are stored
  and only scanned for decoys, not for other ids.
- The note's content is checked only for digits and ids.
- A stolen private key works until a person stops the agent.
- Score updates are read-then-write without a transaction, so concurrent requests could race.
- The Postgres store holds one connection with no reconnect, and is slow from India (about 2 s per
  dashboard refresh; the database is in Ireland).
- `GET /agents` is public. The admin token is printed and passed in the link after `#`.
- The coordinator may assign any eligible agent; the gateway does not force the top-ranked one.
- A demoted agent can practise back; there is no ban for repeat offenders.
- Established agents' starting scores are invented sample history (labelled in the log).

## Not done yet
One-page write-up, demo video, Git repository and secret check before submission, TestSprite,
deployment (Render or AWS). `requirements.txt` has not been tried on a clean machine.

## Questions worth answering
1. Is there any way to raise a score without doing checked work, or to lower someone else's?
2. Can an agent read data beyond its level, or act after being stopped?
3. Is discovery and teamwork convincing enough for 25 points, given the workers follow rules?
4. What would you cut or simplify before the live code interview?
