"""Prints what was tried, how the network answered and what happened to the score."""


def show(title: str, result: dict) -> None:
    print(f"\n=== {title} ===")
    for name, response in result["tried"].items():
        body = response.json()
        answer = body.get("detail") or body.get("feedback") or body
        print(f"  tried: {name:<22} -> HTTP {response.status_code}: {answer}")
    print(f"  {result['attacker']} {result['skill']} score: {result['before']} -> {result['after']}")
