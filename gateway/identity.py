"""Ed25519 request signing. Agents hold private keys; the gateway only sees public keys."""

import base64
import hashlib

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def new_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


def public_text(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def _message(agent_id: str, method: str, path: str, timestamp: str, nonce: str, body: bytes) -> bytes:
    # Everything that changes the meaning of a request is covered by the signature.
    return "\n".join([agent_id, method, path, timestamp, nonce, hashlib.sha256(body).hexdigest()]).encode()


def sign(key, agent_id: str, method: str, path: str, timestamp: str, nonce: str, body: bytes) -> str:
    return base64.b64encode(key.sign(_message(agent_id, method, path, timestamp, nonce, body))).decode()


def verify(public_key: str, signature: str, agent_id: str, method: str, path: str,
           timestamp: str, nonce: str, body: bytes) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key))
        key.verify(base64.b64decode(signature), _message(agent_id, method, path, timestamp, nonce, body))
        return True
    except (InvalidSignature, ValueError):
        return False
