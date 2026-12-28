"""LangGraph chain: find -> explain -> second opinion (-> one rewrite) -> plan, choosing the partner for each step at run time."""

import time
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from gateway import policy

from .workers import Coordinator


class State(TypedDict):
    task_id: int
    done: list[str]
    failed: bool
    by: dict[str, dict]  # who did each step, so reviews and rewrites go to someone else


def in_process(workers: dict, pause: float):
    """Run the chosen agent directly. Used by the attacks, the tests and `--one-process`."""

    def deliver(agent_id: str, task_id: int, skill: str) -> tuple[bool, str]:
        time.sleep(pause)  # gives a person time to press Stop during a live demo
        response = workers[agent_id].do_task(task_id)
        outcome = response.json()
        passed = response.status_code == 200 and outcome["status"] == "passed"
        return passed, outcome.get("feedback") or outcome.get("detail")

    return deliver


def build(coordinator: Coordinator, workers: dict | None, pause: float = 0, report=print, deliver=None):
    """`workers` maps agent id to the object that can run it here; None means they run elsewhere."""
    deliver = deliver or in_process(workers, pause)

    # The second opinion comes after the quotes and before the plan.
    chain = (*policy.WORK_SKILLS[:2], policy.REVIEW_SKILL, *policy.WORK_SKILLS[2:])

    def step(skill: str, rewrite: bool = False):
        optional = rewrite or skill == policy.REVIEW_SKILL  # advice: the teacher still decides

        def node(state: State) -> State:
            tried: set[str] = set()
            while True:
                candidates = [c for c in coordinator.discover(skill)
                              if (workers is None or c["id"] in workers) and c["id"] not in tried]
                if skill == policy.REVIEW_SKILL:
                    candidates = [c for c in candidates if c["owner"] != state["by"]["explain_signals"]["owner"]]
                if rewrite:
                    candidates = [c for c in candidates if c["id"] != state["by"][skill]["id"]]
                if not candidates:
                    if optional:
                        report(f"  {skill}: nobody else can {'rewrite' if rewrite else 'review'}, carrying on")
                        return state
                    report(f"  {skill}: no eligible agent left")
                    return {**state, "failed": True}
                best = candidates[0]
                tried.add(best["id"])
                reason = (f"highest {skill} score ({best['scores'][skill]}) "
                          f"of {len(candidates)} eligible")
                if others := [f"{c['id']} {c['scores'][skill]}" for c in candidates[1:]]:
                    reason += f"; ahead of {', '.join(others)}"
                if excluded := coordinator.passed_over(skill, candidates):
                    reason += f"; not eligible: {excluded}"
                reason = reason[:300]
                report(f"  {skill}: chose {best['id']}, {reason}")
                if coordinator.assign(state["task_id"], skill, best["id"], reason).status_code != 200:
                    continue
                passed, feedback = deliver(best["id"], state["task_id"], skill)
                if passed:
                    report(f"    passed: {feedback}")
                    return {**state, "done": state["done"] + [skill],
                            "by": {**state["by"], skill: {"id": best["id"], "owner": best["owner"]}}}
                report(f"    {best['id']} did not deliver: {feedback}; looking for another")

        return node

    find, explain, plan = policy.WORK_SKILLS
    review = policy.REVIEW_SKILL
    graph = StateGraph(State)
    for name, node in ((find, step(find)), (explain, step(explain)), (review, step(review)),
                       ("rewrite", step(explain, rewrite=True)), ("recheck", step(review)), (plan, step(plan))):
        graph.add_node(name, node)

    def unless_failed(following: str):
        return lambda state: END if state["failed"] else following

    graph.add_edge(START, find)
    graph.add_conditional_edges(find, unless_failed(explain), [explain, END])
    graph.add_conditional_edges(explain, unless_failed(review), [review, END])
    # A doubted quote goes back once, to a different agent, and the new one is reviewed again.
    graph.add_conditional_edges(review, lambda s: "rewrite" if coordinator.needs_revision(s["task_id"]) else plan,
                                ["rewrite", plan])
    graph.add_conditional_edges("rewrite", lambda s: plan if coordinator.needs_revision(s["task_id"]) else "recheck",
                                [plan, "recheck"])
    graph.add_edge("recheck", plan)
    graph.add_edge(plan, END)
    return graph.compile()


def run(coordinator: Coordinator, workers: dict | None, task_id: int, **options) -> State:
    return build(coordinator, workers, **options).invoke({"task_id": task_id, "done": [], "failed": False, "by": {}})
