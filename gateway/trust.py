"""Reputation is per skill and changes only here, always with a logged reason."""

from . import policy
from .store import Store


def score(store: Store, agent_id: str, skill: str) -> int:
    row = store.one("SELECT score FROM reputation WHERE agent_id=? AND skill=?", agent_id, skill)
    return row["score"] if row else policy.START_SCORE


def change(store: Store, agent_id: str, skill: str, delta: int, reason: str, ceiling: int = 100) -> int:
    before = score(store, agent_id, skill)
    store.run("INSERT INTO reputation VALUES (?,?,?) ON CONFLICT(agent_id, skill) DO NOTHING",
              agent_id, skill, policy.START_SCORE)
    # One statement, so two changes at the same moment cannot overwrite each other.
    # A score already above the ceiling is left where it is.
    store.changed("UPDATE reputation SET score = CASE WHEN score + ? < 0 THEN 0 "
                  "WHEN score + ? <= ? THEN score + ? WHEN score > ? THEN score ELSE ? END "
                  "WHERE agent_id=? AND skill=?",
                  delta, delta, ceiling, delta, ceiling, ceiling, agent_id, skill)
    after = score(store, agent_id, skill)
    store.log(agent_id, "reputation", f"{skill}: {before} -> {after} ({reason})")
    return after


def fail(store: Store, agent_id: str, skill: str) -> None:
    """Bad work costs points and always ends access to records, however good the history was."""
    before = score(store, agent_id, skill)
    after = min(before - policy.FAIL_PENALTY, policy.RECORDS_THRESHOLD - 1)
    change(store, agent_id, skill, after - before, "bad work")


def change_all(store: Store, agent: dict, delta: int, reason: str) -> None:
    """For misconduct, as opposed to poor work: every skill pays."""
    for skill in agent["skills"]:
        change(store, agent["id"], skill, delta, reason)


def data_level(store: Store, agent: dict, skill: str) -> str:
    """The lower of what the owner granted and what the agent has earned."""
    return level_for(agent, score(store, agent["id"], skill))


def level_for(agent: dict, current: int) -> str:
    earned = current >= policy.RECORDS_THRESHOLD
    return "records" if earned and agent["grant_level"] == "records" else "aggregate"
