"""Safe, non-executing inspection of the values a kepy store keeps.

A value is a pickle, optionally gzipped. Nothing here ever runs code from
a pickle: the opcode stream is only read, and a value is decoded for a
summary only when it holds plain data opcodes.
"""

from __future__ import annotations

import gzip
import hashlib
import pickle
import pickletools

__all__ = ["classify", "decode", "logical_digest", "summarize"]


def decode(stored: bytes, compressed: bool) -> bytes:
    """Return the pickle bytes behind a stored value."""
    return gzip.decompress(stored) if compressed else stored


def logical_digest(stored: bytes, compressed: bool) -> str:
    """Return the SHA-256 of the pickle bytes, whatever the compression."""
    return hashlib.sha256(decode(stored, compressed)).hexdigest()


def classify(
    payload: bytes,
    binary_ops: list[str],
    framing_ops: list[str],
    code_ops: list[str],
) -> str:
    """Return ``binary``, ``data``, ``object`` or ``opaque`` for a pickle.

    ``binary`` is a lone bytes value, ``data`` is built from plain data
    opcodes only, ``object`` needs code to be rebuilt and ``opaque`` is
    not a readable pickle.
    """
    try:
        names = [op.name for op, _, _ in pickletools.genops(payload)]
    except (ValueError, IndexError, KeyError, AssertionError):
        return "opaque"
    body = [name for name in names if name not in framing_ops]
    if len(body) == 2 and body[0] in binary_ops and body[1] == "STOP":
        return "binary"
    if any(name in code_ops for name in body):
        return "object"
    return "data"


def summarize(payload: bytes, kind: str, limit: int) -> str:
    """Return a short human summary of one value."""
    digest = hashlib.sha256(payload).hexdigest()[:12]
    if kind == "data":
        text = repr(pickle.loads(payload))  # noqa: S301 - data opcodes only
        if len(text) > limit:
            text = text[: limit - 3] + "..."
        return text
    return f"<{kind} {len(payload)} bytes sha256:{digest}>"
