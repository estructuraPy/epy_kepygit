"""Decode plain-data pickles WITHOUT running any code.

The opcode stream of a pickle is interpreted here, one data opcode at a
time, by this module's own small stack machine. Nothing is imported,
looked up or called from the input: ``pickle.loads`` is never used, and
any opcode outside the plain-data set (``GLOBAL``, ``REDUCE``, ``BUILD``,
extension codes, persistent ids, sets, ...) makes the value *opaque*
(:func:`decode_plain` returns ``None``).

Plain data means ``dict``, ``list``, ``tuple``, ``str``, ``bytes``,
``int``, ``float``, ``bool`` and ``None``, nested at will.
"""

from __future__ import annotations

import hashlib
import pickletools
from typing import Any, NamedTuple

__all__ = [
    "MISSING",
    "PlainValue",
    "canonical",
    "decode_plain",
    "digest_of",
    "same",
    "summary_of",
]


class _Missing:
    """The absence of a value (a deleted key, a record that is gone)."""

    def __repr__(self) -> str:
        return "MISSING"


MISSING: Any = _Missing()
_MARK = object()

_CONSTANTS = {"NONE": None, "NEWTRUE": True, "NEWFALSE": False}
_ATOMS = frozenset(
    {
        "INT",
        "BININT",
        "BININT1",
        "BININT2",
        "LONG",
        "LONG1",
        "LONG4",
        "FLOAT",
        "BINFLOAT",
        "UNICODE",
        "BINUNICODE",
        "SHORT_BINUNICODE",
        "BINBYTES",
        "SHORT_BINBYTES",
    }
)
_IGNORED = frozenset({"PROTO", "FRAME"})
_PUTS = frozenset({"PUT", "BINPUT", "LONG_BINPUT"})
_GETS = frozenset({"GET", "BINGET", "LONG_BINGET"})
_EMPTY = {"EMPTY_LIST": list, "EMPTY_DICT": dict, "EMPTY_TUPLE": tuple}
_SMALL_TUPLES = {"TUPLE1": 1, "TUPLE2": 2, "TUPLE3": 3}


class PlainValue(NamedTuple):
    """A decoded plain-data value and the protocol it was pickled with."""

    value: Any
    protocol: int


class _OpaqueError(Exception):
    """The stream is not plain data (internal control flow)."""


def _above_mark(stack: list[Any]) -> list[Any]:
    at = len(stack) - 1
    while stack[at] is not _MARK:
        at -= 1
    items = stack[at + 1 :]
    del stack[at:]
    return items


def _pairs(items: list[Any]) -> dict[Any, Any]:
    if len(items) % 2:
        raise _OpaqueError
    return dict(zip(items[0::2], items[1::2], strict=True))


def _expect(target: Any, kind: type) -> Any:
    if type(target) is not kind:
        raise _OpaqueError
    return target


def _step(
    name: str,
    arg: Any,
    stack: list[Any],
    memo: dict[int, Any],
) -> None:
    if name in _ATOMS:
        stack.append(arg)
    elif name in _CONSTANTS:
        stack.append(_CONSTANTS[name])
    elif name in _EMPTY:
        stack.append(_EMPTY[name]())
    elif name == "MARK":
        stack.append(_MARK)
    elif name in _SMALL_TUPLES:
        count = _SMALL_TUPLES[name]
        items = stack[-count:]
        del stack[-count:]
        stack.append(tuple(items))
    elif name == "TUPLE":
        stack.append(tuple(_above_mark(stack)))
    elif name == "LIST":
        stack.append(_above_mark(stack))
    elif name == "DICT":
        stack.append(_pairs(_above_mark(stack)))
    elif name == "APPEND":
        item = stack.pop()
        _expect(stack[-1], list).append(item)
    elif name == "APPENDS":
        items = _above_mark(stack)
        _expect(stack[-1], list).extend(items)
    elif name == "SETITEM":
        value = stack.pop()
        key = stack.pop()
        _expect(stack[-1], dict)[key] = value
    elif name == "SETITEMS":
        pairs = _pairs(_above_mark(stack))
        _expect(stack[-1], dict).update(pairs)
    elif name == "MEMOIZE":
        memo[len(memo)] = stack[-1]
    elif name in _PUTS:
        memo[int(arg)] = stack[-1]
    elif name in _GETS:
        stack.append(memo[int(arg)])
    else:
        raise _OpaqueError


def _protocol(ops: list[Any]) -> int:
    first = ops[0]
    if first[0].name == "PROTO":
        return int(first[1])
    return max(op.proto for op, _, _ in ops)


def decode_plain(payload: bytes) -> PlainValue | None:
    """Return the plain value a pickle holds, or ``None`` when opaque.

    The pickle is only read: its opcodes are interpreted here, so no
    class is looked up and no callable is run, whatever the bytes say.
    """
    try:
        ops = list(pickletools.genops(payload))
        stack: list[Any] = []
        memo: dict[int, Any] = {}
        for op, arg, _ in ops[:-1]:  # genops ends every stream at STOP
            if op.name not in _IGNORED:
                _step(op.name, arg, stack, memo)
        if len(stack) != 1 or stack[0] is _MARK:
            return None
        return PlainValue(stack[0], _protocol(ops))
    except (
        _OpaqueError,
        ValueError,
        IndexError,
        KeyError,
        TypeError,
        AssertionError,
        OverflowError,
    ):
        return None


def canonical(value: Any) -> str:
    """Return an unambiguous text of a plain value (dict order ignored).

    Raises:
        TypeError: The value is not plain data.
    """
    if value is MISSING:
        return "<missing>"
    if value is None:
        return "n"
    if isinstance(value, bool):
        return "b1" if value else "b0"
    kind = type(value)
    if kind is int:
        return f"i{value}"
    if kind is float:
        return f"f{value!r}"
    if kind is str:
        return f"s{len(value)}:{value}"
    if kind is bytes:
        return "y" + value.hex()
    if kind is list or kind is tuple:
        tag = "l" if kind is list else "t"
        return tag + "[" + ",".join(canonical(item) for item in value) + "]"
    if kind is dict:
        body = sorted(
            f"{canonical(k)}={canonical(v)}" for k, v in value.items()
        )
        return "d{" + ",".join(body) + "}"
    raise TypeError(f"{kind.__name__} is not plain data")


def same(left: Any, right: Any) -> bool:
    """Return whether two plain values are equal, type for type."""
    return left is right or canonical(left) == canonical(right)


def digest_of(value: Any) -> str | None:
    """Return a SHA-256 of a plain value, ``None`` for ``MISSING``."""
    if value is MISSING:
        return None
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def summary_of(value: Any, limit: int) -> str | None:
    """Return a short ``repr`` of a plain value, ``None`` for ``MISSING``."""
    if value is MISSING:
        return None
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."
