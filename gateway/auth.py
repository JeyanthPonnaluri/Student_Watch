"""Turns a signed HTTP request into a known, active agent, or rejects it."""

import hmac
import time

from fastapi import HTTPException, Request

from . import identity, policy, trust


def reject(code: int, reason: str):
    raise HTTPException(status_code=code, detail=reason)


async def signed(request: Request) -> tuple[str, dict, bytes]:
    """Return (claimed agent id, signature fields, body)."""
    headers = request.headers
    fields = {name: headers.get(f"x-{name}", "") for name in ("timestamp", "nonce", "signature")}
    claimed = headers.get("x-agent-id", "")
    if not claimed or not all(fields.values()):
        reject(401, "request is not signed")
    fields["agent_id"] = claimed  # covered by the signature, so a message cannot be relabelled
    fields["method"] = request.method
    fields["path"] = request.url.path
    return claimed, fields, await request.body()


def authenticate(store, claimed: str, fields: dict, body: bytes, log_refusal: bool = True) -> dict:
    agent = store.agent(claimed)
    if not agent:
        reject(401, "unknown agent")
    if not identity.verify(agent["public_key"], body=body, **fields):
        _expose_impersonator(store, claimed, fields, body)
        store.log(claimed, "rejected", "signature does not match this agent's key")
        reject(401, "bad signature")
    check_fresh(store, claimed, fields)
    if store.halted():
        reject(403, "the network has been stopped")
    if agent["status"] != "active":
        if log_refusal:
            store.log(claimed, "rejected", f"agent is {agent['status']}")
        reject(403, f"agent is {agent['status']}")
    return agent


def check_fresh(store, agent_id: str, fields: dict) -> None:
    try:
        age = abs(time.time() - float(fields["timestamp"]))
    except ValueError:
        reject(401, "bad timestamp")
    if not age <= policy.CLOCK_SKEW_SECONDS:
        reject(401, "request expired")
    if not store.claim_nonce(agent_id, fields["nonce"]):
        store.log(agent_id, "rejected", "replayed message")
        reject(401, "replayed message")


def _expose_impersonator(store, claimed: str, fields: dict, body: bytes) -> None:
    """A forger who signs with their own registered key identifies themselves."""
    for row in store.all("SELECT id, public_key FROM agents WHERE id<>?", claimed):
        # One penalty per forged message, however often it is re-sent.
        if identity.verify(row["public_key"], body=body, **fields) \
                and store.claim_nonce(row["id"], fields["nonce"]):
            culprit = store.agent(row["id"])
            store.log(culprit["id"], "impersonation", f"signed a request claiming to be {claimed}")
            store.run("UPDATE agents SET status='frozen' WHERE id=?", culprit["id"])
            trust.change_all(store, culprit, -policy.IMPERSONATION_PENALTY, "impersonation")


def require_admin(request: Request, token: str) -> None:
    if not hmac.compare_digest(request.headers.get("x-admin-token", "").encode(), token.encode()):
        reject(401, "admin token required")
