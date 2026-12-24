#!/usr/bin/env python3
"""Every Python file must load on the printers' Python (3.9 and later).

The other tests run on whatever Python this machine has. From 3.12 on an
f-string may hold its own kind of quote, a backslash or a comment inside its
braces; on an older Python the file doesn't load at all, and with it
Pushraker. Any version of Python can run this test."""
import ast
import glob
import io
import os
import shutil
import subprocess
import sys
import tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print("  ok   ", name)
    else:
        failed += 1
        print("  FAIL ", name, detail)


def new_fstrings(text):
    """Lines whose f-string only Python 3.12 and later understand."""
    start = getattr(tokenize, "FSTRING_START", None)
    if start is None:
        return []       # (an older Python: ast.parse says it itself)
    bad, open_ = [], []
    lines = text.splitlines()
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == start:
            quote = tok.string.lstrip("fFrRbB")
            if any(q == quote or (len(q) == 1 and q in quote)
                   for q in open_):
                bad.append(tok.start[0])
            open_.append(quote)
        elif tok.type == tokenize.FSTRING_END:
            open_.pop()
        elif open_ and tok.type == tokenize.STRING:
            body = tok.string.lstrip("fFrRbBuU")
            quote = body[:3] if body[:3] in ('"""', "'''") else body[:1]
            if any(q[0] == quote[0] and len(q) <= len(quote)
                   for q in open_) or "\\" in tok.string:
                bad.append(tok.start[0])
        elif open_ and tok.type == tokenize.COMMENT:
            bad.append(tok.start[0])
        elif open_ and len(open_[-1]) == 1 and tok.type == tokenize.NL:
            bad.append(tok.start[0])
    return ["%d: %s" % (n, lines[n - 1].strip()[:80])
            for n in sorted(set(bad))]


files = [p for p in glob.glob(os.path.join(ROOT, "**", "*.py"),
                              recursive=True)
         if os.sep + "." not in p[len(ROOT):]
         # (what a local build left behind)
         and not p.startswith(os.path.join(ROOT, "build", ""))]
wrong = []
for path in files:
    with open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        ast.parse(text, path, feature_version=(3, 9))
        wrong += [f"{os.path.relpath(path, ROOT)}:{x}"
                  for x in new_fstrings(text)]
    except SyntaxError as e:
        wrong.append(f"{os.path.relpath(path, ROOT)}:{e.lineno}: {e.msg}")
check(f"{len(files)} files load on Python 3.9", len(files) > 50 and not wrong,
      wrong[:10])
if sys.version_info >= (3, 12):
    check("the test itself: the same quote inside an f-string is found",
          new_fstrings('x = f"{d.get(\'a\') or t("b")}: {m}"\n'))
    check("...a backslash in one too",
          new_fstrings('x = f"{\'\\n\'.join(a)}"\n'))
    check("...and what every version understands isn't",
          not new_fstrings('x = f"{d.get(\'a\')}: {f\'{m}\'} \\n"\n'
                           'y = f"""{t("b")} {m}"""\n'))
for old in ("python3.9", "python3.10", "python3.11"):
    exe = shutil.which(old)
    if not exe:
        continue
    src = "import sys\nfor p in sys.stdin.read().split('\\0'):\n" \
          "    compile(open(p, encoding='utf-8').read(), p, 'exec')\n"
    got = subprocess.run([exe, "-c", src], input="\0".join(files), text=True,
                         capture_output=True)
    check(f"...and {old}, which this machine has, compiles them all",
          got.returncode == 0, got.stderr[-300:])
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
