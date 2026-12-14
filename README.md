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

## Layout

```
src/epy_kepygit/
├── _api.py              # the one public API module
├── _config/             # store_format.epyson: block separator and diff labels
├── _core/               # _loader (catalog reader), _text (blocks, sha, diff_text)
├── _design/             # _store (KepyGit, Version)
└── epy_suite_connect/   # _adapters/_registry (get_suite_info)
```

Gate: `ruff check .`, `pyright src`, `pytest` (branch coverage, 100% required),
`python housekeeper.py --strict`.
