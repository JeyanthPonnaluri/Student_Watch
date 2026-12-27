# StudentWatch: agents must earn access to children's data

A teacher asks who may need support. AI agents find the students, give the facts and suggest help.
The teacher decides. All data is made up.

## Design
    teacher -> coordinator picks agents -> signal finder -> reason checker -> support planner -> teacher
    every request passes one GATEWAY: signature, permission, trust, leak check, log, stop

- **Profiles and discovery:** each agent has skills, an owner, a permission and a score per skill.
  The coordinator picks the best eligible agent and logs who else was considered and why not.
- **Identity:** every request is signed (Ed25519), usable once and for one minute.
- **Trust:** an agent needs 40 to see records. Code re-checks all work: pass +10; fail -25 and below
  40; impersonation -30 and frozen; leak -50 and frozen. Reviews never count.
- **Why it is hard to cheat:** scores move on checked work, not on opinions.
- **Bonus, decoy students:** each agent gets its own fake records, so a leaked copy names its source.
  The idea came from honeytokens; the AI suggested applying them to agent trust.

## Attack results
| Attack | What the bad agent tried | Response | Score |
|---|---|---|---|
| Impersonation | Forged signature, replay, taking the name | All refused, attacker frozen | 50 to 20 |
| Fake reviews | Five extra accounts, five stars each | Stored, ranking unchanged | 40 to 40 |
| Bad work | Left a student out, reported success | Rejected, another agent finished | 70 to 39 |
| Insider leak (ours) | Passed copied records to an accomplice | Blocked, both frozen | 90 to 40 |

## What still gets through
- An impersonator using an unregistered key is refused but cannot be identified or penalised.
- A stolen private key works until a person stops the agent.
- Rewritten or encoded student ids get past the leak check.
- A quoted teacher comment is checked to be that student's own sentence, not to be relevant.
- The planner's note is not checked for meaning. The dashboard says so and the teacher decides.
- The top agent gets all the work, so backups rarely gain score.

## Left out, and why
- Predicting who will fail: unprovable and unsafe. Flags follow published rules.
- Messaging parents: the rules forbid contacting people.
- Blockchain: one gateway and one log are enough for one school.
- Separate agent processes: agents sign real HTTP requests but run in one program.

## AI log
**Used for:** comparing ideas, writing the code and tests (Claude Code), review and random attacks
(a second AI agent). Gemini words the planner's advice from signal names, and picks a sentence from each flagged
student's comment, so **comments are sent to Gemini** (made up here; no names or ids).

**What it got wrong:** false and insulting explanations passed the check; a stranger could freeze
honest agents; practice could be farmed to 100; a captured message could frame its honest sender;
an agent could publish a student id as its name. All fixed, with tests.

**What I changed or rejected:** I chose Early Warning over a study-helper idea; added LangGraph
although the AI said it would not improve speed; added Supabase and Gemini; and had the dashboard
rebuilt because I could not understand the first one.
