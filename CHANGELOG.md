# Changelog

All notable changes to epy_kepygit are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `kepy_versions`, `kepy_content`, `kepy_diff`, `kepy_restore` and
  `kepy_version_diff`: the one-call history of a document of a store.
- Engineering criteria sets: category `_criteria` of `ConfigStore`
  (`<set_id>.epyson`, identity `criteria_set_id`). Each record says whether a
  clause (`basis: code`, with `cite_key` and `locus`) or a written reason
  (`basis: engineering`) supports the value, with its options or range. Every
  read and write is validated; a user overlay changes only `value`, `reason`
  and `confirm_with` of a shipped criterion.
- `ConfigStore.read_criteria_set`, `read_criterion` (value plus origin
  `shipped` or `user`) and `criteria_sets_holding`; `Criterion`, `CriteriaSet`,
  `CriteriaError`, `CRITERIA_CATEGORY` and `validate_criteria_set`.
- `KepyGit.blob(sha)` reads one binary asset by its hash and verifies it.
- A UNC path inside a sentence, `//server/share`, `/srv`, `/data` and `~/` are recognised as absolute paths.
- `/etc`, `/usr`, `/projects`, `/d/...` and rooted `\Users\` paths are recognised as absolute paths.
- `ProjectStore`: the namespace contract of the shared project `.kepy`, with
  portable paths and a path scanner.
- The public-path pickler and the `load_settings`, `load_settings_record`,
  `require`, `validate_standard` and `load_standard_record` entry points, with
  the `StandardChain` `complement_with` resolver.

### Changed

- The public module is `kepygit`.
- The emitter refuses a value JSON cannot carry, naming its key path.
- Only the compact stored layout is read.

### Fixed

- Copies of a `.db` store are found: the shipped `store_suffixes` lists `.kepy`
  and `.db`, as the README says.
- `apply_plan` no longer drops what only a later copy holds in tables of other
  libraries: rows are united by primary key, differing rows are `row:` clashes,
  views, indexes, triggers and added columns are kept, and what cannot be united
  raises `ForeignTableError`.
- `ConfigStore.categories` and `catalogue` list only the categories the library
  ships, never a private or backup folder of the user's home.
- An empty overlay table keeps the shipped rows and the home variable is the
  user root.

## [0.4.0]

- The suite `ConfigStore` and the single `epyson`/`epyx` reader and writer.

## [0.3.0]

- Reconciliation of values by path and documents by block, role policies,
  report and deterministic apply.

## [0.2.0]

- Reconciliation of diverged copies of one kepy project.

## [0.1.0]

- Versioning, line diffs and restore over the kepy store.
