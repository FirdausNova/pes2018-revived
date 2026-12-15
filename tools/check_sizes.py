"""Size audit for pes18_revived. Usage: python tools/check_sizes.py [--strict]

Reports files and functions over the limits in docs/MAINTAINABILITY.md.
Known offenders live in tools/size_baseline.json; they may not grow.
With --strict the script exits 1 on any NEW violation or any growth.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "tools" / "size_baseline.json"

FILE_LIMIT = 400        # source modules
TEST_LIMIT = 500        # test files
FUNC_LIMIT = 80         # functions / methods in source
TEST_FUNC_LIMIT = 150   # e2e test functions are allowed to be longer
EXEMPT = {"pes18_server/team_data.py"}  # pure data tables


def collect() -> dict[str, int]:
    found: dict[str, int] = {}
    for path in sorted(ROOT.glob("**/*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith((".git/", "_ref/", "md/")) or rel in EXEMPT:
            continue
        text = path.read_text(encoding="utf-8")
        limit = TEST_LIMIT if rel.startswith("tests/") else FILE_LIMIT
        lines = text.count("\n") + 1
        if lines > limit:
            found[rel] = lines
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                size = node.end_lineno - node.lineno + 1
                func_limit = TEST_FUNC_LIMIT if rel.startswith("tests/") else FUNC_LIMIT
                if size > func_limit:
                    found[f"{rel}::{node.name}"] = size
    return found


def main() -> int:
    strict = "--strict" in sys.argv
    found = collect()
    baseline: dict[str, int] = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
    if "--update-baseline" in sys.argv:
        BASELINE.write_text(json.dumps(found, indent=2, sort_keys=True) + "\n")
        print(f"baseline updated: {len(found)} entries")
        return 0

    bad = 0
    for key, size in sorted(found.items(), key=lambda kv: -kv[1]):
        old = baseline.get(key)
        if old is None:
            status, bad = "NEW   ", bad + 1
        elif size > old:
            status, bad = "GREW  ", bad + 1
        else:
            status = "known "
        print(f"{status} {size:5d}  {key}")
    for key in sorted(set(baseline) - set(found)):
        print(f"fixed  {'-':>5}  {key}  (remove from baseline)")
    print(f"\n{len(found)} over limit, {bad} new or growing")
    return 1 if (strict and bad) else 0


if __name__ == "__main__":
    sys.exit(main())
