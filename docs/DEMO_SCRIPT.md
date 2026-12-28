# Demo script (about 3 minutes)

## Before recording
    cd /Users/ponnalurijeyanth/Documents/Social_network_agents/studentwatch
    source .venv/bin/activate
Close the `.env` file and any window showing keys. Use a large terminal font. Use local storage
(no `--supabase`), which is faster. Stop any old server with Ctrl+C.

## 1. The idea (20 seconds)
Say: "AI agents help a teacher find students who may need support. They handle children's data,
so they have to earn access, and a teacher makes the decision."

## 2. Teamwork and human control (80 seconds)
Run `python run_demo.py --serve --pause 8`, open the link, then press Enter in the terminal.
- Point at the three steps: "Each helper is a separate program with its own key. The coordinator picks
  each one by trust score. No person chooses."
- While step 1 says **Working now**, click **Stop this helper**. Say: "Signal Finder 2 takes over."
- When the banner says **Your turn**, show a student: the reasons, the teacher's words and the suggested
  help. Say: "The AI chose this sentence. Code checked that the teacher really wrote it."
  Only say this if the terminal printed `quotes chosen using: model`.
- Point at step 3: "A helper from another owner gives a second opinion on each quote, because code
  cannot judge that. It can only warn me."
- Click **Something's wrong**, then **Suggestions not helpful**. Say: "Code cannot judge advice, so the
  teacher does. Only the planner loses trust." Click **Ask again**: Support Planner 2 takes the job.
  Click **Approve plan**.
- Open **What happened** to show why each helper was chosen.

## 3. The attacks (60 seconds)
Press Ctrl+C. Run each and read the last lines aloud.

| Command | Say |
|---|---|
| `python -m attacks.impersonation` | "Forged, replayed and name-stealing requests are refused. The attacker is frozen." |
| `python -m attacks.fake_reviews` | "Five fake five-star reviews. The ranking does not move." |
| `python -m attacks.bad_work` | "It left a student out. Code caught it and another agent finished." |
| `python -m attacks.irrelevant_quote` | "These quotes are genuine, so code accepts them. A second agent catches them." |
| `python -m attacks.insider_leak` | "Our own extra attack: decoy records trace a leak to its source." |

Then run `python redteam.py --minutes 0.25` and say: "This mixes attacks at random and checks our
promises after every move. It is evidence, not proof."

## 4. Honesty (20 seconds)
Say: "What still gets through: a stolen key, rewritten student IDs, and the wording of the
planner's note, which the teacher has to judge."

## Likely questions on the live call
| Question | Where to look |
|---|---|
| How is a forged request refused? | `gateway/auth.py`, `gateway/identity.py` |
| How is bad work caught? | `gateway/checks.py` |
| How does the teacher's decision affect trust? | `decide` in `gateway/teacher_routes.py`; points in `gateway/policy.py` |
| How would you change the access threshold? | `RECORDS_THRESHOLD` in `gateway/policy.py`, then `pytest` |
| Where is the partner chosen? | `agents/workflow.py`, and `/discover` in `gateway/agent_routes.py` |
| How do the agents run and talk? | `network.py` starts them; `agents/process.py` is one agent's loop |
| What does the AI model actually do? | `agents/gemini.py`: picks approved actions, writes a note and picks a sentence from the teacher's comment |
| Why agents, if code can check the answer? | Checkable work is where a new agent earns access safely. What code cannot check gets a second agent and then the teacher |
| Where is the AI? | It chooses the quote, words the advice and judges the quote. It never decides who is flagged |
| How good is the AI? | "Unwarned wrong quotes went from 3 to 0 of 135, on AI-written cases. It is weak on indirect evidence." |
| Who checks the reviewer? | Only the teacher's decision: `score_reviewer` in `gateway/teacher_routes.py` |
