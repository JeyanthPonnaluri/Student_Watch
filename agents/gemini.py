"""Asks Gemini to choose actions and write notes. Only signal names are sent, never student ids."""

import json
import os

import httpx

from gateway import policy

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
# Tried in order: the first is the quickest, the second covers an overload. GEMINI_MODEL goes first.
MODELS = ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite")

SCHEMA = {"type": "object", "required": ["plans"], "properties": {"plans": {"type": "array", "items": {
    "type": "object", "required": ["case", "actions", "note"], "properties": {
        "case": {"type": "integer"}, "note": {"type": "string"},
        "actions": {"type": "array", "items": {
            "type": "object", "required": ["signal", "code"],
            "properties": {"signal": {"type": "string"}, "code": {"type": "string"}}}}}}}}}


class GeminiWriter:
    def __init__(self, api_key: str, model: str | None = None, transport=None):
        self.key = api_key
        chosen = model or os.environ.get("GEMINI_MODEL")
        self.models = tuple(dict.fromkeys((chosen, *MODELS) if chosen else MODELS))
        self.client = httpx.Client(timeout=8, transport=transport)

    def __call__(self, cases: list[list[str]]) -> dict[int, dict]:
        """`cases` is one list of signals per student. Returns {case number: {actions, note}}."""
        prompt = (
            "You help a teacher support school students. For each case pick exactly one action per "
            "signal, only from the approved codes, and write one kind sentence telling the teacher how to "
            "help. Speak to the teacher, not the student. No numbers or names. Do not label the student.\n"
            f"Approved codes: {json.dumps(policy.APPROVED_ACTIONS)}\n"
            f"Cases: {json.dumps([{'case': n, 'signals': s} for n, s in enumerate(cases)])}")
        for model in self.models[:-1]:
            try:
                return self._ask(model, prompt)
            except httpx.HTTPError:
                pass  # busy or slow: try the next one
        return self._ask(self.models[-1], prompt)

    def _ask(self, model: str, prompt: str) -> dict[int, dict]:
        response = self.client.post(URL.format(model=model), headers={"x-goog-api-key": self.key}, json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseFormat": {"text": {"mimeType": "APPLICATION_JSON", "schema": SCHEMA}}},
        })
        response.raise_for_status()
        text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
        return {plan["case"]: plan for plan in json.loads(text)["plans"]}
