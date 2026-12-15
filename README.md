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
3. Decide. Per clash use `plan.resolve(unit, "mine" | "theirs" | "base" |
   "both" | "manual", manual=value)`. In bulk, state a policy by name:

   ```python
   from epy_kepygit import ResolutionPolicy
   plan.apply_policy(ResolutionPolicy("engineer owns the model", None,
                                      author="engineer", path_prefix="state:model"))
   ```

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

Give a project a stable identity once, when it is created:
`declare_project("project.kepy")`. Files created before identities existed
are linked by shared history, or by your explicit confirmation.

## Layout

```
src/epy_kepygit/
├── _api.py              # the one public API module
├── _config/             # store_format, reconcile_settings, sync_conflict_patterns
├── _core/               # _loader, _text (blocks, sha, diff_text), _pickles
├── _design/             # _store, _reader, _engine, _plan, _writer, _sync ...
└── epy_suite_connect/   # _adapters (get_suite_info, reconciliation door)
```

Gate: `ruff check .`, `pyright src`, `pytest` (branch coverage, 100% required),
`python housekeeper.py --strict`.
