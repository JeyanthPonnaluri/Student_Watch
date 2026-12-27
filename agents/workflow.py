"""LangGraph chain: find -> explain -> plan, choosing the partner for each step at run time."""

import time
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from gateway import policy

from .workers import Coordinator


class State(TypedDict):
    task_id: int
    done: list[str]
    failed: bool


def build(coordinator: Coordinator, workers: dict, pause: float = 0, report=print):
    """`workers` maps agent id to the object that can run it in this process."""

    def step(skill: str):
        def node(state: State) -> State:
            tried: set[str] = set()
            while True:
                candidates = [c for c in coordinator.discover(skill)
                              if c["id"] in workers and c["id"] not in tried]
                if not candidates:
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
                time.sleep(pause)  # gives a person time to press Stop during a live demo
                response = workers[best["id"]].do_task(state["task_id"])
                outcome = response.json()
                if response.status_code == 200 and outcome["status"] == "passed":
                    report(f"    passed: {outcome['feedback']}")
                    return {**state, "done": state["done"] + [skill]}
                report(f"    {best['id']} did not deliver: "
                       f"{outcome.get('feedback') or outcome.get('detail')}; looking for another")

        return node

    graph = StateGraph(State)
    for skill in policy.WORK_SKILLS:
        graph.add_node(skill, step(skill))
    graph.add_edge(START, policy.WORK_SKILLS[0])
    for current, following in zip(policy.WORK_SKILLS, policy.WORK_SKILLS[1:] + (END,)):
        graph.add_conditional_edges(current, lambda s, nxt=following: END if s["failed"] else nxt)
    return graph.compile()


def run(coordinator: Coordinator, workers: dict, task_id: int, **options) -> State:
    return build(coordinator, workers, **options).invoke({"task_id": task_id, "done": [], "failed": False})
