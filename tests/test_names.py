#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
"""Names the code uses that aren't there, and functions defined twice: two
branches merged side by side can leave either, with no conflict to show it."""

import ast
import glob
import os
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
FILES = [f for d in ("src", "harnesses", "plugins", "install", "tools")
         for f in glob.glob(os.path.join(ROOT, d, "**", "*.py"),
                            recursive=True)]
bad = []
for path in FILES:
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for scope in [tree] + [n for n in ast.walk(tree)
                           if isinstance(n, ast.ClassDef)]:
        seen = {}
        for n in scope.body:
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    or any("setter" in ast.dump(d) for d in n.decorator_list):
                continue
            if n.name in seen:
                bad.append(f"{os.path.relpath(path, ROOT)}: {n.name} defined "
                           f"at line {seen[n.name]} and again at {n.lineno}")
            seen[n.name] = n.lineno
print("  ok    each function is defined once" if not bad
      else "  FAIL  " + "; ".join(bad))
try:
    import pyflakes  # noqa: F401
    out = subprocess.run([sys.executable, "-m", "pyflakes"] + FILES,
                         capture_output=True, text=True).stdout
    lost = [x for x in out.splitlines() if "undefined name" in x]
    print("  ok    each name is there" if not lost
          else "  FAIL  " + "; ".join(lost))
    bad += lost
except ImportError:
    print("  (pyflakes isn't installed: names not checked)")
    if os.environ.get("CI"):
        bad.append("pyflakes")
        print("  FAIL  skipped in CI")
print(f"\n{2 - bool(bad)} passed, {len(bad)} failed")
sys.exit(1 if bad else 0)
