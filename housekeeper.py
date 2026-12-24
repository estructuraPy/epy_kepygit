#!/usr/bin/env python3
"""Housekeeper for epy_kepygit, enforcing the standard library layout.

Usage:
    python housekeeper.py            # dry-run: report only
    python housekeeper.py --apply    # delete caches
    python housekeeper.py --strict   # exit 1 on any layout violation

Rules enforced (SPEC_estructura_estandar_2026-12-14.md):

* the package root holds only ``__init__.py``, ``py.typed`` and ONE API module;
* the package holds exactly the four standard folders;
* ``_config`` holds only ``.epyson`` files named after a declared ``*_id``;
* no ``__main__.py`` anywhere in the package;
* ``tests/`` mirrors ``src/<package>/`` module by module;
* no skipped test.
"""

from __future__ import annotations

import argparse
import ast
import json
import shutil
import sys
from pathlib import Path

LIB_ROOT = Path(__file__).resolve().parent
PACKAGE = "epy_kepygit"
API_MODULE = "kepygit.py"
PURPOSE_FOLDER = "_design"
REQUIRED_FOLDERS = frozenset(
    {"_config", "_core", PURPOSE_FOLDER, "epy_suite_connect"}
)
ROOT_FILES = frozenset({"__init__.py", "py.typed", API_MODULE})
DIRS_TO_DELETE = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
EXTENSIONS_TO_DELETE = {".pyc", ".pyo"}
SKIP_NAMES = {"skip", "skipif", "xfail", "importorskip"}


def collect_targets(root: Path) -> list[Path]:
    """Return the cache directories and bytecode files under ``root``."""
    targets: list[Path] = []
    for path in root.rglob("*"):
        if ".git" in path.parts or "_archive" in path.parts:
            continue
        in_cache = any(
            parent.name in DIRS_TO_DELETE for parent in path.parents
        )
        is_cache_dir = path.is_dir() and path.name in DIRS_TO_DELETE
        is_bytecode = path.suffix in EXTENSIONS_TO_DELETE and not in_cache
        if is_cache_dir or is_bytecode:
            targets.append(path)
    return targets


def _package_dir(lib_root: Path) -> Path:
    return lib_root / "src" / PACKAGE


def audit_package_layout(lib_root: Path) -> list[str]:
    """Check the package root, the four folders and ``_config``."""
    pkg = _package_dir(lib_root)
    if not pkg.is_dir():
        return [f"src/{PACKAGE}/ not found"]
    violations: list[str] = []
    folders = {
        c.name for c in pkg.iterdir() if c.is_dir() and c.name != "__pycache__"
    }
    for missing in sorted(REQUIRED_FOLDERS - folders):
        violations.append(f"required folder {missing}/ is missing")
    for extra in sorted(folders - REQUIRED_FOLDERS):
        violations.append(f"folder {extra}/ is not one of the four standard")
    for child in sorted(pkg.iterdir()):
        if child.is_file() and child.name not in ROOT_FILES:
            violations.append(f"loose file at the package root: {child.name}")
    for name in sorted(ROOT_FILES):
        if not (pkg / name).is_file():
            violations.append(f"package root lacks {name}")
    for main in pkg.rglob("__main__.py"):
        violations.append(f"{main.relative_to(pkg).as_posix()}: forbidden")
    violations.extend(_audit_config(pkg / "_config"))
    return violations


def _audit_config(config: Path) -> list[str]:
    """``_config`` holds plural category folders of ``.epyson`` entries.

    Every entry's FIRST key is the category's singular plus ``_id`` and
    its value equals the file stem; nothing else lives in ``_config``.
    """
    violations: list[str] = []
    if not config.is_dir():
        return violations
    for path in sorted(config.iterdir()):
        if path.name == "__pycache__":
            continue
        if not path.is_dir():
            violations.append(f"_config/{path.name}: not in a category")
            continue
        key = f"{path.name.strip('_').removesuffix('s')}_id"
        for entry in sorted(path.rglob("*")):
            where = f"_config/{path.name}/{entry.name}"
            if entry.is_dir() and entry.name != "__pycache__":
                violations.append(f"{where}/: no subfolders")
            elif entry.is_file() and entry.suffix != ".epyson":
                violations.append(f"{where}: only .epyson allowed")
            elif entry.is_file():
                data = json.loads(entry.read_text(encoding="utf-8"))
                if next(iter(data), None) != key or data[key] != entry.stem:
                    violations.append(
                        f"{where}: first key must be {key!r} == the stem"
                    )
    return violations


def audit_tests_layout(lib_root: Path) -> list[str]:
    """``tests/`` holds only mirror folders and the API module's test."""
    tests = lib_root / "tests"
    if not tests.is_dir():
        return ["tests/ not found"]
    violations: list[str] = []
    for child in sorted(tests.iterdir()):
        if child.name in {"__pycache__", ".pytest_cache"}:
            continue
        if child.is_dir():
            if child.name not in REQUIRED_FOLDERS:
                violations.append(
                    f"tests/{child.name}/ has no src/{PACKAGE}/{child.name}/"
                )
        elif child.name not in {f"test_{API_MODULE}", "conftest.py"}:
            violations.append(f"tests/{child.name}: loose test file")
    return violations


def audit_module_mirror(lib_root: Path) -> list[str]:
    """Every src module has ``tests/<same dir>/test_<name>.py``."""
    pkg = _package_dir(lib_root)
    violations: list[str] = []
    for module in sorted(pkg.rglob("*.py")):
        if "__pycache__" in module.parts or module.name == "__init__.py":
            continue
        rel = module.relative_to(pkg)
        name = f"test_{rel.stem.lstrip('_')}.py"
        want = lib_root / "tests" / rel.parent / name
        if not want.is_file():
            violations.append(
                f"src/{PACKAGE}/{rel.as_posix()} lacks "
                f"{want.relative_to(lib_root).as_posix()}"
            )
    return violations


def _is_skip(node: ast.AST) -> bool:
    """Whether ``node`` is a pytest skip/xfail mark or call."""
    target = node.func if isinstance(node, ast.Call) else node
    return isinstance(target, ast.Attribute) and target.attr in SKIP_NAMES


def audit_no_skipped_tests(lib_root: Path) -> list[str]:
    """Reject any skip, skipif, xfail or importorskip in ``tests/``."""
    violations: list[str] = []
    for path in sorted((lib_root / "tests").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if _is_skip(node):
                rel = path.relative_to(lib_root).as_posix()
                violations.append(f"{rel}:{node.lineno}: forbidden skip")
    return violations


def _report(title: str, violations: list[str]) -> None:
    """Print one audit's verdict."""
    if not violations:
        print(f"\n  {title}: OK")
        return
    print(f"\n  {title}: {len(violations)} violation(s)")
    for item in violations:
        print(f"    [!] {item}")


def main() -> None:
    """Run the housekeeper command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="delete caches")
    parser.add_argument(
        "--strict", action="store_true", help="exit 1 on any violation"
    )
    args = parser.parse_args()

    print(f"  Housekeeper: {LIB_ROOT.name}")
    targets = collect_targets(LIB_ROOT)
    print(f"  Cache items: {len(targets)}")
    if args.apply:
        for target in targets:
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            else:
                target.unlink(missing_ok=True)

    audits = {
        "Package layout": audit_package_layout(LIB_ROOT),
        "Tests layout": audit_tests_layout(LIB_ROOT),
        "Module mirror": audit_module_mirror(LIB_ROOT),
        "Skipped tests": audit_no_skipped_tests(LIB_ROOT),
    }
    for title, violations in audits.items():
        _report(title, violations)
    if args.strict and any(audits.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
