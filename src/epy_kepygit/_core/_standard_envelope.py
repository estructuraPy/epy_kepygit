"""The canonical envelope of a standard or method slice, validated against its schema.

The schema is DATA (``_config/_settings/standard_envelope.epyson``): keys, order, types, vocabularies, reserved and
prohibited keys and the rule titles. This module only applies it. :func:`validate_standard` checks ONE file and returns
every finding with its rule id; :func:`load_standard_record` reads an entry through a library's ``ConfigStore`` and
refuses it, by rule id, when it breaks the envelope. Suite-wide rules (SC002, SC009, SC011 to SC013 and the cross-file
halves of SC005, SC008 and SC010) belong to the coordination tool.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from epy_kepygit._core._config_store import ConfigEntryError, ConfigStore
from epy_kepygit._core._epyson import read_epyson
from epy_kepygit._core._loader import STORE
from epy_kepygit._core._settings_views import load_settings_record

__all__ = [
    "ENVELOPE_ENTRY",
    "Finding",
    "StandardRecordError",
    "child_governor",
    "load_standard_record",
    "schema",
    "validate_standard",
]

ENVELOPE_ENTRY: Final[str] = "standard_envelope"
"""The ``_settings`` entry that holds the envelope schema."""

STANDARDS_CATEGORY: Final[str] = "_standards"
"""The folder that holds norms, the default category of :func:`load_standard_record`."""


class StandardRecordError(ConfigEntryError):
    """A standard or method entry that breaks the envelope; the message lists every finding by rule id."""

    def __init__(self, where: str, findings: list[Finding]) -> None:
        self.findings = tuple(findings)
        listing = "; ".join(str(f) for f in findings)
        super().__init__(f"{where} breaks the standard envelope: {listing}")


@dataclass(frozen=True)
class Finding:
    """One refusal of one rule, located by its path inside the file."""

    rule: str
    message: str
    path: tuple[str, ...] = ()

    def __str__(self) -> str:
        where = ".".join(self.path) if self.path else "<file>"
        return f"{self.rule} {where}: {self.message}"


def schema() -> dict[str, Any]:
    """Return the envelope schema entry of this library (user edits applied)."""
    return load_settings_record(STORE, ENVELOPE_ENTRY)


def child_governor(node: Mapping[str, Any], key: str, inherited: Any) -> Any:
    """Return the source that governs ``node[key]``: the nearest one, ``None`` when none does.

    The object's own source governs its keys when it has no ``covers`` or when ``covers`` names the key; an object
    without its own source passes down the source that governs it. A malformed own source still counts as governing
    (``{}``) so one broken source reports once, not once per leaf.
    """
    if "source" not in node:
        return inherited
    own = node["source"]
    if not isinstance(own, Mapping):
        return {}
    if "covers" not in own:
        return own
    covers = own["covers"]
    return own if isinstance(covers, list) and key in covers else None


# --------------------------------------------------------------------------------------------------------------
# The validator
# --------------------------------------------------------------------------------------------------------------


class _Checker:
    """One validation run over one document."""

    def __init__(self, data: dict[str, Any], category: str, stem: str) -> None:
        self.schema = data
        self.category = category
        self.stem = stem
        self.spec = data["categories"][category]
        self.reserved = frozenset(data["reserved_body_keys"])
        self.envelope = [entry["key"] for entry in self.spec["keys"]]
        self.out: list[Finding] = []

    def add(self, rule: str, message: str, path: tuple[str, ...]) -> None:
        self.out.append(Finding(rule, message, path))

    # -- envelope --------------------------------------------------------------------------------------------

    def run(self, doc: Mapping[str, Any]) -> list[Finding]:
        id_key = self.spec["id_key"]
        first = next(iter(doc), None)
        if first != id_key or doc[id_key] != self.stem:
            found = "nothing" if first is None else f"{first}={doc[first]!r}"
            self.add(
                "SC001",
                f"must start with {id_key}={self.stem!r}; found {found}",
                (),
            )
        self.check_order(doc)
        status = self.check_envelope(doc)
        self.check_forbidden(doc)
        self.check_body(doc, status)
        return self.out

    def check_order(self, doc: Mapping[str, Any]) -> None:
        names = [self.spec["id_key"], *self.envelope]
        present = [key for key in doc if key in names]
        expected = [key for key in names if key in doc]
        if present != expected or list(doc)[: len(present)] != present:
            self.add(
                "SC003",
                f"the envelope keys must come first, once, in this order: {names}",
                (),
            )

    def check_envelope(self, doc: Mapping[str, Any]) -> str | None:
        status = (
            doc["audit_status"]
            if isinstance(doc.get("audit_status"), str)
            else None
        )
        for entry in self.spec["keys"]:
            key = entry["key"]
            if key not in doc:
                if entry["required"]:
                    self.add(
                        "SC003", "required envelope key is missing", (key,)
                    )
                continue
            problem = self.problem(entry, doc[key], status)
            if problem:
                self.add("SC003", problem, (key,))
        stub = self.schema["stub_status"]
        if status == stub:
            for key, value in doc.items():
                if self.is_body(key) and value is not None:
                    self.add(
                        "SC003",
                        f"audit_status {stub!r} carries no data blocks; this one is not null",
                        (key,),
                    )
        return status

    def problem(
        self, entry: Mapping[str, Any], value: Any, status: str | None
    ) -> str | None:
        """Describe how ``value`` breaks the rule of one envelope key, or None when it holds."""
        kind = entry["type"]
        vocab = self.schema["vocabularies"]
        if kind == "str":
            return self.text_problem(entry, value, status, vocab)
        if kind == "int":
            ok = isinstance(value, int) and not isinstance(value, bool)
            return None if ok else f"must be an integer, got {value!r}"
        if kind == "list_str":
            return self.list_problem(entry, value, status, vocab)
        if (
            not isinstance(value, dict)
            or not all(isinstance(k, str) for k in value)
            or not all(
                isinstance(v, str) and v.strip() for v in value.values()
            )
        ):
            return "must be an object of key -> non-empty reason text"
        return None

    @staticmethod
    def text_problem(
        entry: Mapping[str, Any],
        value: Any,
        status: str | None,
        vocab: Mapping[str, list[str]],
    ) -> str | None:
        if value is None and entry.get("null_allowed_when_status") == status:
            return None
        if not isinstance(value, str):
            return f"must be a string, got {value!r}"
        if "min_chars" in entry and len(value.strip()) < entry["min_chars"]:
            return f"needs at least {entry['min_chars']} characters"
        if "pattern" in entry and not re.match(entry["pattern"], value):
            return f"{value!r} does not match {entry['pattern']!r}"
        if "vocabulary" in entry and value not in vocab[entry["vocabulary"]]:
            return f"{value!r} is not in the {entry['vocabulary']} vocabulary {vocab[entry['vocabulary']]}"
        return None

    @staticmethod
    def list_problem(
        entry: Mapping[str, Any],
        value: Any,
        status: str | None,
        vocab: Mapping[str, list[str]],
    ) -> str | None:
        if not isinstance(value, list) or not all(
            isinstance(item, str) and item for item in value
        ):
            return "must be a list of non-empty strings"
        if (
            "empty_allowed_when_status" in entry
            and not value
            and entry["empty_allowed_when_status"] != status
        ):
            return "must not be empty"
        if "vocabulary" in entry:
            allowed = vocab[entry["vocabulary"]]
            bad = [item for item in value if item not in allowed]
            if bad:
                return f"{bad} not in the {entry['vocabulary']} vocabulary {allowed}"
        return None

    def is_body(self, key: str) -> bool:
        return key not in self.envelope and key != self.spec["id_key"]

    def check_forbidden(self, doc: Mapping[str, Any]) -> None:
        for key in self.spec["forbidden_keys"]:
            if key in doc:
                self.add(
                    "SC014",
                    f"a {self.category} entry carries no {key!r}",
                    (key,),
                )

    # -- body ------------------------------------------------------------------------------------------------

    def check_body(self, doc: Mapping[str, Any], status: str | None) -> None:
        prohibited = self.schema["prohibited_keys"]["top_level"]
        forbidden = self.spec["forbidden_keys"]
        for key, value in doc.items():
            if not self.is_body(key) or key in forbidden:
                continue
            path = (key,)
            if key in prohibited:
                self.add("SC004", f"prohibited key; {prohibited[key]}", path)
            elif isinstance(value, Mapping):
                self.walk(value, path, None)
            elif value is not None:
                self.add(
                    "SC003",
                    "a body key must be a block (an object) or null",
                    path,
                )
        self.check_nulls(doc, (), self.body_names(doc))
        self.check_supersedes(doc)

    def body_names(self, doc: Mapping[str, Any]) -> list[str]:
        return [key for key in doc if self.is_body(key)]

    def check_supersedes(self, doc: Mapping[str, Any]) -> None:
        if "complement_with" in self.envelope:
            self.check_complement(doc, ())
            complement = doc.get("complement_with")
            superseded = doc.get("supersedes")
            if isinstance(complement, list) and isinstance(superseded, list):
                clash = sorted(set(complement) & set(superseded))
                if clash:
                    self.add(
                        "SC010",
                        f"complement_with names editions this one supersedes: {clash}",
                        ("complement_with",),
                    )

    def check_complement(
        self, node: Mapping[str, Any], path: tuple[str, ...]
    ) -> None:
        if "complement_with" not in node:
            return
        value = node["complement_with"]
        where = (*path, "complement_with")
        if not isinstance(value, list) or not all(
            isinstance(item, str) and item for item in value
        ):
            self.add("SC008", "must be a list of cite-key strings", where)
        elif self.stem in value:
            self.add("SC008", "a standard never complements itself", where)

    def check_nulls(
        self,
        node: Mapping[str, Any],
        path: tuple[str, ...],
        keys: list[str],
    ) -> None:
        """SC006: every null among ``keys`` has a reason and every reason names a null."""
        needs = node.get("needs_source", {})
        if not isinstance(needs, Mapping):
            return  # reported as a malformed needs_source by the envelope or the walk
        for key in keys:
            if node[key] is None and key not in needs:
                self.add(
                    "SC006",
                    "null without a needs_source reason",
                    (*path, key),
                )
        for key, reason in needs.items():
            if key not in node or node[key] is not None:
                self.add(
                    "SC006",
                    "needs_source names a key that is not null",
                    (*path, "needs_source", str(key)),
                )
            elif not isinstance(reason, str) or not reason.strip():
                self.add(
                    "SC006",
                    "a needs_source reason must be non-empty text",
                    (*path, "needs_source", str(key)),
                )

    def walk(
        self, node: Mapping[str, Any], path: tuple[str, ...], inherited: Any
    ) -> None:
        if "source" in node:
            self.check_source(node, path)
        if "note" in node and not isinstance(node["note"], str):
            self.add("SC003", "a note must be text", (*path, "note"))
        if "needs_source" in node and not isinstance(
            node["needs_source"], Mapping
        ):
            self.add(
                "SC006",
                "needs_source must be an object of key -> reason",
                (*path, "needs_source"),
            )
        if "complement_with" in node:
            self.check_inner_complement(node, path)
        prohibited = self.schema["prohibited_keys"]["block"]
        data_keys: list[str] = []
        for key, value in node.items():
            if key in self.reserved:
                continue
            here = (*path, key)
            if key in prohibited:
                self.add("SC004", f"prohibited key; {prohibited[key]}", here)
                continue
            data_keys.append(key)
            governor = child_governor(node, key, inherited)
            if isinstance(value, Mapping):
                self.walk(value, here, governor)
            elif value is not None and governor is None:
                self.add(
                    "SC005",
                    "a value with no governing source: give its object a source (or a covers naming it)",
                    here,
                )
        self.check_nulls(node, path, data_keys)

    def check_inner_complement(
        self, node: Mapping[str, Any], path: tuple[str, ...]
    ) -> None:
        if "complement_with" in self.spec["forbidden_keys"]:
            self.add(
                "SC014",
                f"a {self.category} entry carries no 'complement_with'",
                (*path, "complement_with"),
            )
        elif len(path) != 1:
            self.add(
                "SC008",
                "complement_with is placed at the top level or in a block, nowhere deeper",
                (*path, "complement_with"),
            )
        else:
            self.check_complement(node, path)

    # -- sources ---------------------------------------------------------------------------------------------

    def check_source(
        self, node: Mapping[str, Any], path: tuple[str, ...]
    ) -> None:
        where = (*path, "source")
        source = node["source"]
        if not isinstance(source, Mapping):
            self.add("SC005", "a source must be an object", where)
            return
        keys = self.schema["source_keys"]
        prohibited = self.schema["prohibited_keys"]["source"]
        for key in source:
            if key in prohibited:
                self.add(
                    "SC004",
                    f"prohibited key; {prohibited[key]}",
                    (*where, key),
                )
            elif key not in keys["required"] and key not in keys["optional"]:
                self.add("SC005", "unknown source key", (*where, key))
        for key in keys["required"]:
            if key not in source:
                self.add(
                    "SC005", "required source key is missing", (*where, key)
                )
        self.check_source_types(source, where)
        self.check_traces(source, where)
        covers = source.get("covers")
        if covers is not None:
            self.check_covers(covers, node, where)

    def check_cite(
        self, source: Mapping[str, Any], where: tuple[str, ...]
    ) -> None:
        cite = source["cite_key"]
        pending = "pending_document" in source
        if cite is None:
            if not pending or not isinstance(source["pending_document"], str):
                self.add(
                    "SC005",
                    "a null cite_key needs pending_document naming the printed document",
                    (*where, "cite_key"),
                )
        elif not isinstance(cite, str) or not cite:
            self.add(
                "SC005",
                "cite_key must be a non-empty string",
                (*where, "cite_key"),
            )
        elif pending:
            self.add(
                "SC005",
                "pending_document is only for a null cite_key",
                (*where, "pending_document"),
            )

    def check_source_types(
        self, source: Mapping[str, Any], where: tuple[str, ...]
    ) -> None:
        if "cite_key" in source:
            self.check_cite(source, where)
        if "section" in source and not (
            isinstance(source["section"], str) and source["section"].strip()
        ):
            self.add(
                "SC005", "section must be non-empty text", (*where, "section")
            )
        if "page" in source and not _is_page(source["page"]):
            self.add(
                "SC005",
                "page must be an integer or printed text",
                (*where, "page"),
            )
        if "page_pdf" in source and not _is_pdf_page(source["page_pdf"]):
            self.add(
                "SC005",
                "page_pdf must be a 1-based integer or a list of them",
                (*where, "page_pdf"),
            )

    def check_traces(
        self, source: Mapping[str, Any], where: tuple[str, ...]
    ) -> None:
        generic = tuple(self.schema["generic_trace_prefixes"])
        for key in ("trace_es", "trace_en"):
            if key not in source:
                continue
            text = source[key]
            if not isinstance(text, str) or not text.strip():
                self.add(
                    "SC007",
                    "a trace template must be non-empty text",
                    (*where, key),
                )
            elif text.strip().startswith(generic):
                self.add(
                    "SC007",
                    "a generic tool-written template; write it reading the page",
                    (*where, key),
                )

    def check_covers(
        self, covers: Any, node: Mapping[str, Any], where: tuple[str, ...]
    ) -> None:
        if not isinstance(covers, list) or not all(
            isinstance(item, str) for item in covers
        ):
            self.add(
                "SC005",
                "covers must be a list of key names",
                (*where, "covers"),
            )
            return
        for name in covers:
            if name in self.reserved or name not in node:
                self.add(
                    "SC005",
                    f"covers names {name!r}, which is not a data key of its object",
                    (*where, "covers"),
                )


def _is_page(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, str) and bool(value.strip())


def _is_pdf_page(value: Any) -> bool:
    if isinstance(value, list):
        return bool(value) and all(_is_one_pdf_page(item) for item in value)
    return _is_one_pdf_page(value)


def _is_one_pdf_page(value: Any) -> bool:
    return (
        isinstance(value, int) and not isinstance(value, bool) and value >= 1
    )


def validate_standard(
    source: Path | str | Mapping[str, Any],
    *,
    category: str | None = None,
    stem: str | None = None,
) -> list[Finding]:
    """Check one standard or method file against the envelope schema (SC001, SC003 to SC008, SC010, SC014).

    Args:
        source: A path to an ``.epyson`` file, or its already loaded record.
        category: The folder kind (``_standards`` or ``_methods``). Taken from the parent folder of a path; required
            for a record.
        stem: The file stem. Taken from a path; required for a record.

    Returns:
        Every finding, each with its rule id; empty when the file holds. Suite-wide rules are not checked here.

    Raises:
        ValueError: When a record comes without ``category`` and ``stem``, or the category has no schema.
    """
    if isinstance(source, Mapping):
        if category is None or stem is None:
            raise ValueError(
                "validate_standard needs category= and stem= for a loaded record."
            )
        document: Mapping[str, Any] = source
    else:
        path = Path(source)
        category = path.parent.name if category is None else category
        stem = path.stem if stem is None else stem
        document = read_epyson(path)
    data = schema()
    if category not in data["categories"]:
        raise ValueError(
            f"{category!r} has no envelope schema; known categories are {sorted(data['categories'])}."
        )
    return _Checker(data, category, stem).run(document)


def load_standard_record(
    store: ConfigStore,
    standard_id: str,
    category: str = STANDARDS_CATEGORY,
) -> dict[str, Any]:
    """Return one standard (or method) entry whole, its envelope checked.

    Args:
        store: The library's :class:`ConfigStore`.
        standard_id: The entry id, which is its cite key.
        category: The folder kind, ``_standards`` unless a method entry is wanted.

    Returns:
        The effective entry (shipped plus the user's edits).

    Raises:
        ConfigEntryError: When the entry is unavailable or breaks the ``*_id`` convention.
        StandardRecordError: When the entry breaks the envelope; the message lists every finding by rule id.
    """
    record = store.read_config(category, standard_id)
    findings = validate_standard(record, category=category, stem=standard_id)
    if findings:
        raise StandardRecordError(
            f"{store.library} {category}/{standard_id}", findings
        )
    return record
