# epy_kepygit

Mini-git versioning and line diffs over the kepy store.

Works with any SQLite store: `.kepy` and `.db` are the same format, so
the same library versions a kepy or a plain database.

- Each document is an ordered list of content-addressed blocks.
- A version stores the block manifest; unchanged blocks are referenced,
  not copied.
- `diff(before, after)` returns a git-style unified line diff.
- `restore(version)` appends a new version and never deletes history.

## Usage

```python
from epy_kepygit import KepyGit

with KepyGit("project.kepy") as git:
    git.commit("report", "# Title\n\nBody")
    git.commit("report", "# Title\n\nBody expanded")
    print(git.diff("report", 1, 2))
```

## One project store shared by every library

`ProjectStore` is the namespace contract of the project `.kepy`:

```python
from epy_kepygit import ProjectStore, portable_path

with ProjectStore("project.kepy", library="epy_analysis", author=author) as s:
    s.write("model", {"ifc": portable_path(ifc, project_root), "nodes": nodes})

with ProjectStore("project.kepy", library="epy_concrete", author=author) as s:
    s.write("design", {"model": s.reference("epy_analysis/model")})
    design = s.resolve(s.read("epy_concrete/design"))
    s.put_asset("figures/beam", png, "image/png")
```

- A library writes only `<library>/<name>`; every library reads every
  namespace. `KepyGit.commit` refuses a namespaced path.
- A record another library owns is referenced by its content hash, never
  copied: an identical record or field is refused by name.
- Every write is a version with its author; `write_many` is one transaction.
- A document holds plain data only (`dict`, `list`, `str`, `int`, finite
  `float`, `bool`, `None`).
- No absolute local path is written: `portable_path` gives the form relative
  to the project root or to a declared root (`EPY_PROJECTS_ROOT`,
  `EPY_REFERENCES_ROOT`); `resolve_portable_path` reads it back.
  `find_absolute_paths(kepy)` lists those already inside a store, history
  included.
- Binaries (figures, IFC, PDF) are kept once by hash with `put_asset` and
  read with `read_asset`.

These documents are ordinary mini-git documents, so they are packaged and
reconciled like any other.

## Reconciling two copies of one project

When a project folder is shared through a cloud service (OneDrive, Google
Drive, Dropbox, Syncthing ...) and two people save at the same time, the
service keeps both files. Nothing is merged for you and nothing is lost:
you decide, and you end with ONE new `.kepy`.

1. Find the copies. Files are linked by the CONTENT of their stores (the
   project identity, or a shared history), never by name alone:

   ```python
   from epy_kepygit import find_project_versions, find_sync_conflicts
   scan = find_sync_conflicts("cloud/project")      # name looks like a conflict copy
   scan = find_project_versions("cloud/project")    # every linked copy
   paths = list(scan.groups[0].paths)
   ```

   Files that are busy, truncated or corrupt (for example half synced)
   are never read: they are listed in `scan.refused` with the reason.
2. Build the plan. The last version both files share is the base; a
   change on one side is taken, an identical change on both is taken
   once, and a different change on both is a clash:

   ```python
   from epy_kepygit import build_plan
   plan = build_plan(paths)          # add confirm_same_project=True only if
                                     # nothing links the files and YOU know
                                     # they are one project
   for clash in plan.clashes:
       print(clash.unit, clash.kind, clash.values, clash.changed_by)
   ```

   Kinds: `modified_both`, `added_both`, `deleted_vs_modified`, `renamed`,
   `binary`. The plan serializes with `plan.to_json()`.

   **Inside a value.** When the engineer changes a beam section and the
   draftsperson moves a wall, both edits live in ONE stored value. A
   value that holds plain data only (dict, list, tuple, str, bytes, int,
   float, bool, None) is read WITHOUT running anything (its pickle opcodes
   are interpreted by this library; anything that needs code stays an
   opaque, whole-value clash) and merged by PATH: one side changed ->
   taken; the same leaf changed differently -> a clash on
   `state:<key>/<dict key>/[<record id>]/<field>`; delete against modify
   at any depth. Records of a list are matched by an id field the PROJECT
   declares; a clash inside a record carries it:

   ```python
   from epy_kepygit import read_project_settings
   cfg = read_project_settings("team.epyson")      # see "Project settings"
   plan = build_plan(paths, project_settings=cfg)
   clash = plan.clashes[0]
   clash.unit      # state:model/walls/[3xYz]/thickness
   clash.record    # {"id_field": "GlobalId", "id": "3xYz", "class": "IfcWall", "name": "W-12"}
   ```

   Two edits to different fields of one record merge by themselves. A list
   without a declared id, a tuple, or a value that needs code clashes as a
   whole. The merged value is re-encoded with the stdlib pickler from the
   decoded plain data at the protocol of the input; every value nobody
   merged keeps its exact original bytes.

   **Documents** are merged block by block (diff3 over the blocks):
   non-overlapping edits merge; overlapping edits clash on that block range
   (`doc:<path>#<start>:<end>`) with every side's text and the base. A
   document clashes whole only when the sides share no ancestor version.
3. Decide. Per clash use `plan.resolve(unit, "mine" | "theirs" | "base" |
   "both" | "manual", manual=value)`. In bulk, state a policy by name:

   ```python
   from epy_kepygit import ResolutionPolicy
   plan.apply_policy(ResolutionPolicy("engineer owns the model", None,
                                      author="engineer", path_prefix="state:model"))
   ```

   Roles: a project declares who owns what and applies it by name, so
   "each role wins on what it owns" is one policy (no role map is shipped):

   ```python
   from epy_kepygit import RolePolicy
   plan.apply_policy(RolePolicy("each role wins on what it owns", cfg))
   ```

   Anything outside every role, owned by a role that did not change it, or
   changed by two authors of the owning role stays a clash.

   Policies never override a decision you already took. A policy that does
   not fit a clash leaves it open; applying a plan with an open clash is
   refused and the open units are listed.
4. Apply. The inputs are never changed; the result is written beside the
   target, verified by reopening it, and only then moved into place:

   ```python
   from epy_kepygit import apply_plan
   result = apply_plan(plan, paths, "cloud/project/final.kepy",
                       reconciled_by="Your Name")
   ```

   The result's history has a merge version with both parents, and the
   resolution of every clash is recorded in `_reconcile_log`. Whatever you
   did not take stays reachable in the imported history (`_version_origin`
   maps renamed versions back to their origin), so "rescue everything" is
   still possible afterwards.

Reporting. `plan.to_report("es" | "en", audit=read_audit(result))` returns
plain data an app can print: sides with author and time, the automatic
takes counted by kind, every clash with path, kind, summarised values, who
changed it and its resolution, and the `_reconcile_log` audit (earlier
reconciliations are carried into the result). `report_languages()` lists
the languages. The plan stamps its time once (`plan.merged_at`), so applying
the same resolved plan twice writes byte-identical files.

### Project settings

The project supplies one `.epyson` (the file stem equals its own `*_id`);
nothing is a default:

```json
{
  "team_settings_id": "team_settings",
  "record_id_fields": ["GlobalId", "id", "key", "name"],
  "roles": {
    "architect": {"authors": ["Ana"], "path_prefixes": ["state:model/walls", "state:model/openings"], "record_classes": ["IfcWall", "IfcOpeningElement"]},
    "structural engineer": {"authors": ["Eva"], "path_prefixes": ["state:model/sections"], "record_classes": ["IfcBeam"]}
  }
}
```

`record_id_fields` are tried in order; the first one every list in play
carries uniquely identifies its records. `path_prefixes` match whole path
segments (`state:model/walls` owns `state:model/walls/[W-1]/t` but not
`state:model/wallsX`); a role may also own the records of given classes.

Give a project a stable identity once, when it is created:
`declare_project("project.kepy")`. Files created before identities existed
are linked by shared history, or by your explicit confirmation.

## Standard slices and `complement_with`

A standard is the union of the slices each library keeps under its cite key
(`_config/_standards/<cite key>.epyson`, books in `_methods`). The envelope
(12 keys, order, vocabularies, reserved and prohibited keys) is data in
`_config/_settings/standard_envelope.epyson`.

- `validate_standard(path_or_record)` checks one file and returns
  `Finding(rule, message, path)` items; every refusal names its rule id
  (`SC001`, `SC003` to `SC008`, `SC010`, `SC014`). Suite-wide rules stay in
  the coordination tool.
- `load_standard_record(store, standard_id)` reads through a `ConfigStore`
  and refuses with `StandardRecordError` listing the findings.
- `StandardChain(library, store, peers)` is the one resolver: `value`,
  `block` (merged per key, lists and scalars whole), `chain` and `record`.
  `peers` are the `epy_suite_connect` doors (modules with `list_config` and
  `read_config`) of libraries the caller already depends on; nothing else
  is imported. Cycles, a complement that goes back to a superseded edition,
  two libraries holding one block and an unreachable cite key are refused by
  name; each result carries value, source, supplying standard, hop and path.

## Layout

```
src/epy_kepygit/
├── kepygit.py              # the one public API module
├── _config/             # store_format, reconcile_settings, standard_envelope, report_text, sync_conflict_patterns
├── _core/               # _loader, _text, _pickles, _plain (safe decoder), _blocks (diff3), _standard_envelope, _standard_chain
├── _design/             # _store, _reader, _engine, _structured, _plan, _roles, _report, _writer ...
└── epy_suite_connect/   # _adapters (get_suite_info, reconciliation door)
```

Gate: `ruff check .`, `pyright src`, `pytest` (branch coverage, 100% required),
`python housekeeper.py --strict`.
