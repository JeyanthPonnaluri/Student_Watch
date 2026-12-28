# AI log (27 and 28 Dec 2026)

Add your own entries as you go, especially what you changed or rejected.

## Used AI for
- Explaining the problem statement and comparing ideas. The AI suggested the school setting,
  Early Warning and Decoy Students; I chose among them.
- Choosing the stack. I chose Supabase and LangGraph. TestSprite was considered but not used. The AI advised against a
  framework for speed, then agreed to LangGraph for the three-step chain.
- Writing the first version of the gateway, agents, attacks, tests and dashboard (Claude Code).

## What the AI got wrong or had to change
- First proposed that trusted agents could see student names; dropped, no agent needs them.
- Proposed a fixed order of agents at first, which left discovery with nothing to choose between.
- First wrote the network-wide stop as a fake task row; replaced it with its own table.
- Decoys alone were weak: they miss a leaker who copies only flagged students. Added blocking
  of any student ID in free-form messages.

- The demo had one eligible agent per job, so discovery was not visible; added backups and a newcomer.
- Stop all agents during a run would have crashed the workflow; fixed and tested.
- The AI's first Gemini model choice (3.8 Flash) was overloaded and timed out in testing;
  switched to 3.1 Flash-Lite with 3.5 Flash-Lite as backup.
- The AI's signatures left out the agent id, so an honest agent could be framed with its own
  message. Found while preparing a review handoff; fixed with tests.
- A second AI agent reviewed the code and found 15 weaknesses, all confirmed. The worst: false or
  insulting explanations passed the check, a stranger could freeze honest agents, and practice could
  be farmed to 100. Fixed with tests, except those listed in the README.
- `redteam.py`, a random attacker, was suggested and first written by a second AI agent. It found
  that an agent could register as `s-1042` and publish a student id; fixed with a test. It does not
  test simultaneous requests and is evidence, not proof.
- Added a quote upgrade: each student has a made-up teacher comment, Gemini picks the sentence
  that explains a flag, and the gateway rejects any quote that is not that student's own sentence.
  A first keyword rule matched "late" inside "lately"; tests caught it.
- Quote test (`evals/`): a second AI agent wrote the harness. My first labels were picked at random,
  so they were thrown out. Claude then wrote the labels for cases it had also written, so the
  scores show agreement between AIs, not with a teacher. It did show a prompt injection working.

- After the AI rated the project against the problem statement, I approved three changes: each agent
  in its own process, a fix for simultaneous practice requests passing 40, and splitting the gateway's
  one large file. The AI's first launcher handed every agent the database password and model key
  through the environment; it caught this on rereading and fixed it, with a test.

- Asked what to improve, the AI spotted in the code, then confirmed by running it, that Stop all
  followed by Resume all left a task stuck for good. Fixed, with tests.

- The AI suggested that the teacher's decision should change trust, then advised skipping it with the
  deadline close. I told it to build it. Its first browser test expected the wrong score, which showed
  that one rejection only moves work to the backup on an agent's first task; the README says so.

- I still could not understand the dashboard, and asked the AI to redesign it as a UI/UX designer:
  one status message with the next step, a progress strip and three tabs, in plainer words.

- Asked how to answer "why agents?" and "where is the AI?", the AI proposed and built a second-opinion
  agent for quote relevance. Measured on the quote cases, Gemini beat the keyword rule clearly, on
  labels that an AI wrote.

- Asked to deepen the AI and the evaluation, the AI added a rewrite loop and a whole-pipeline test.
  The test showed its own first design gained nothing: it fixed two quotes and broke two. It changed the
  rule so a rewrite is used only if accepted, then measured again on fresh answers.
- I asked for a better-looking dashboard; the AI added a visual design with each student's numbers drawn.

## What I changed or rejected
I chose Early Warning over a study-helper idea; added LangGraph
although the AI said it would not improve speed; added Supabase and Gemini; and had the dashboard
rebuilt because I could not understand the first one.
