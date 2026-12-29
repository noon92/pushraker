#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What GitHub runs when a release's tag is pushed (publish.yml): its own
scripts, run here in a made-up repository, with a stand-in for gh.

  python3 tests/test_publish.py
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOW = os.path.join(HERE, "..", ".github", "workflows", "publish.yml")

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name} {detail}")


def script(step, workflow=WORKFLOW):
    """The script of a step of a workflow, by the step's name."""
    with open(workflow, encoding="utf-8") as f:
        lines = f.read().split(f"      - name: {step}\n", 1)[1].splitlines()
    out = []
    for line in lines[lines.index("        run: |") + 1:]:
        if line.strip() and not line.startswith(" " * 10):
            break
        out.append(line)
    return textwrap.dedent("\n".join(out)) + "\n"


def run(step, folder, workflow=WORKFLOW, **env):
    """As GitHub's runner does: bash, ending at the first error."""
    env = dict(os.environ, **env)
    return subprocess.run(["bash", "-e", "-c", script(step, workflow)], cwd=folder,
                          env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, universal_newlines=True)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def test_version():
    print("The tag's version and the files'")
    with tempfile.TemporaryDirectory() as tmp:
        def files(project, package, needs, manifest):
            write(f"{tmp}/pyproject.toml", f'version = "{project}"\n')
            write(f"{tmp}/src/pushraker/__init__.py",
                  f'__version__ = "{package}"\n')
            write(f"{tmp}/src/pushraker/extensions.json", '{"ref": "x"}')
            write(f"{tmp}/install/bespok3d/klipper_requirements.txt",
                  f"pushraker=={needs}\n")
            write(f"{tmp}/install/bespok3d/manifest.json",
                  json.dumps({"version": manifest}))
            write(f"{tmp}/tools/catalog.py", "")
        new, old = "0.5.0b3", "0.5.0b2"
        files(new, new, new, new)
        r = run("Refuse a test build", tmp, GITHUB_REF_NAME="v" + new)
        check("the same everywhere: published", r.returncode == 0, r.stdout)
        said = []
        for n in range(4):
            files(*[old if i == n else new for i in range(4)])
            r = run("Refuse a test build", tmp, GITHUB_REF_NAME="v" + new)
            said.append((r.returncode, old in r.stdout))
        check("one of them still the version before: refused, before PyPI "
              "has it", said == [(1, True)] * 4, said)


def test_notes():
    print("The release's notes")
    with tempfile.TemporaryDirectory() as tmp:
        def git(*args, text=None):
            subprocess.run(["git", "-c", "user.name=x", "-c",
                            "user.email=x@example.com", *args], cwd=tmp,
                           check=True, input=text, universal_newlines=True,
                           stdout=subprocess.PIPE)
        # gh: no release there yet; what it is given is kept
        write(f"{tmp}/bin/gh", '#!/bin/sh\ntest "$2" != view || exit 1\n'
              'echo "$@" > gh.txt\n')
        os.chmod(f"{tmp}/bin/gh", 0o755)
        path = f"{tmp}/bin{os.pathsep}{os.environ['PATH']}"
        git("init", "-q")
        git("commit", "-q", "--allow-empty", "-m", "Long ago")
        git("tag", "v0.5.0b2")
        git("commit", "-q", "--allow-empty", "-m", "Builds")
        git("tag", "ffmpeg-7.1.1-4")
        git("commit", "-q", "--allow-empty", "-m", "A fix\n\nWhat it does")
        git("tag", "v0.5.0b3")

        def notes(tag):
            r = run("Write the release notes", tmp, TAG=tag, PATH=path)
            with open(f"{tmp}/notes.md", encoding="utf-8") as f:
                return r, f.read()
        r, text = notes("v0.5.0b3")
        check("since the release before, not since the FFmpeg builds'",
              r.returncode == 0 and "since v0.5.0b2" in text
              and "- **Builds**" in text
              and "- **A fix**\n  What it does\n" in text
              and "Long ago" not in text, text)
        check("a beta is named to pip, which brings none by itself",
              "pip install --upgrade pushraker==0.5.0b3`" in text, text)
        for n in range(8):
            git("commit", "-q", "--allow-empty", "-F", "-",
                text=f"Big {n}\n\n" + "word " * 5000)
        git("tag", "v0.5.0")
        r, text = notes("v0.5.0")
        with open(f"{tmp}/gh.txt") as f:
            asked = f.read()
        check("more than GitHub takes (125000 characters): cut, so that "
              "there is a release", r.returncode == 0
              and 90000 < len(text) < 125000 and "**Big 0**" in text
              and "The rest is in the list of commits." in text
              and "release create v0.5.0 " in asked, (len(text), asked))
        check("...with how to install it", text.rstrip().endswith(
            "`pip install --upgrade pushraker`, then "
            "`python -m pushraker install`."), text[-200:])


DOCKER = """#!/bin/sh
echo "docker $*" >> "$CALLS"
case "$*" in
  "login "*) cat > /dev/null;;
  *"inspect ghcr.io/noon92/pushraker:latest "*)
    [ -n "$LATEST" ] || { echo "ERROR: $IMAGE:latest: not found" >&2; exit 1; }
    [ "$LATEST" != broken ] || { echo "ERROR: 503" >&2; exit 1; }
    printf '%s\\n%s\\n\\n' "$LATEST" "$LATEST";;
  *"inspect ghcr.io/noon92/pushraker:beta "*)
    [ -n "$BETA" ] || { echo "ERROR: $IMAGE:beta: not found" >&2; exit 1; }
    printf '%s\\n%s\\n\\n' "$BETA" "$BETA";;
esac
"""


def test_image_names(folder):
    print("The Docker image's names")
    write(os.path.join(folder, "bin", "docker"), DOCKER)
    os.chmod(os.path.join(folder, "bin", "docker"), 0o755)
    shutil.copytree(os.path.join(HERE, "..", "tools"),
                    os.path.join(folder, ".now", "tools"))
    calls = os.path.join(folder, "calls")

    def names(tag, latest="", beta=""):
        write(calls, "")
        r = run("Publish it", folder, os.path.join(
            os.path.dirname(WORKFLOW), "docker.yml"),
            PATH=os.path.join(folder, "bin") + ":" + os.environ["PATH"],
            CALLS=calls, LATEST=latest, BETA=beta, TAG=tag, TOKEN="x",
            GITHUB_ACTOR="someone", IMAGE="ghcr.io/noon92/pushraker")
        with open(calls, encoding="utf-8") as f:
            made = [x for x in f.read().splitlines()
                    if "imagetools create" in x]
        if r.returncode or len(made) != 1:
            return r.stdout, made
        parts = made[0].split()
        both = parts[-2:] == [f"ghcr.io/noon92/pushraker:{tag[1:]}-{a}"
                              for a in ("amd64", "arm64")]
        return [parts[i + 1].rsplit(":", 1)[1] for i, x in enumerate(parts)
                if x == "-t"] if both else made[0]

    for tag, latest, beta, want in (
            ("v0.5.0b4", "", "", ["0.5.0b4", "beta"]),
            ("v0.5.0", "", "0.5.0b4", ["0.5.0", "latest", "beta"]),
            ("v0.5.1b1", "0.5.0", "0.5.0", ["0.5.1b1", "beta"]),
            ("v0.5.0.1", "0.5.0", "0.5.1b1", ["0.5.0.1", "latest"]),
            ("v0.5.0", "0.5.1", "0.6.0b1", ["0.5.0"]),
            ("v0.5.0", "0.5.0", "0.5.0", ["0.5.0", "latest", "beta"])):
        got = names(tag, latest, beta)
        check(f"{tag}, with {latest or 'no'} latest and {beta or 'no'} "
              f"beta: {', '.join(want)}", got == want, got)
    got = names("v0.5.0", "broken", "0.5.1")
    check("the registry doesn't answer: no name is taken",
          isinstance(got, tuple) and "503" in got[0] and got[1] == [], got)


INSPECT = """#!/bin/sh
echo "docker $*" >> "$CALLS"
case "$*" in
  "login "*) cat > /dev/null;;
  *"inspect ghcr.io/noon92/pushraker:latest "*) say=$LATEST;;
  *"inspect ghcr.io/noon92/pushraker:beta "*) say=$BETA;;
  "run "*) echo 6.6.3; exit 0;;
  *" -") cat >> "$CALLS";;
esac
case "$say" in
  broken) echo "ERROR: 503" >&2; exit 1;;
  none) echo "ERROR: not found" >&2; exit 1;;
esac
for x in $say; do echo "$x"; done
"""


def test_newer_tornado():
    print("Is there a newer Tornado")
    sys.path.insert(0, os.path.join(HERE, "..", "tools"))
    import newer_tornado as nt

    def there(**more):
        f = {"yanked": False, "requires_python": ">=3.11"}
        return {"releases": dict({"6.5.10": [dict(
            f, requires_python=">=3.9")], "6.6.2": [f, f]}, **{
                k.replace("_", "."): v for k, v in more.items()})}
    ok = {"yanked": False, "requires_python": ">=3.11"}
    for what, more, want in (
            ("the newest", {"6_6_10": [ok]}, "6.6.10"),
            ("not a beta", {"6_7_0b1": [ok], "6_7_0rc1": [ok],
                            "7_0_dev1": [ok]}, "6.6.2"),
            ("not one that was withdrawn", {"6_6_3": [dict(
                ok, yanked=True)]}, "6.6.2"),
            ("one with a file left", {"6_6_3": [dict(
                ok, yanked=True), ok]}, "6.6.3"),
            ("not one without files", {"6_6_3": []}, "6.6.2"),
            ("not one for a newer Python", {"6_7_0": [dict(
                ok, requires_python=">=3.13")]}, "6.6.2"),
            ("one corrected after it", {"6_6_2_post1": [ok]},
             "6.6.2.post1")):
        got = nt.newest(there(**more), (3, 12))
        check(what, got == want, got)
    check("an older Python: its newest",
          nt.newest(there(), (3, 10)) == "6.5.10")
    check("what a Python has to be", nt.runs_on("!=3.0.*, >=3.6,<4", (3, 12))
          and not nt.runs_on("!=3.12.*", (3, 12))
          and not nt.runs_on("~=3.12", (3, 12)) and nt.runs_on(None, (3, 12)))
    check("the images that have an older one, or don't say",
          nt.old(["0.5.0=6.6.1", "0.5.0=6.6.2", "0.5.1b1=6.6.3",
                  "0.4.9="], "6.6.2") == ["v0.5.0", "v0.4.9"])
    check("both names on one release: once", nt.old(
        ["0.5.0=6.6.1", "0.5.0=6.6.1"], "6.6.2") == ["v0.5.0"])
    try:
        nt.old(['0.5.0"];x=6'], "6.6.2")
        e = None
    except ValueError as x:
        e = x
    check("a label that is no release: refused", e is not None)


def test_daily(folder):
    print("The Docker image, once a day")
    flow = os.path.join(os.path.dirname(WORKFLOW), "docker.yml")
    write(os.path.join(folder, "bin", "docker"), INSPECT)
    os.chmod(os.path.join(folder, "bin", "docker"), 0o755)
    ok = [{"yanked": False, "requires_python": ">=3.11"}]
    write(os.path.join(folder, "pypi.json"), json.dumps(
        {"releases": {"6.6.2": ok, "6.6.3": ok}}))
    with open(os.path.join(HERE, "..", "tools", "newer_tornado.py"),
              encoding="utf-8") as f:
        text = f.read()
    there = "https://pypi.org/pypi/tornado/json"
    assert there in text
    write(os.path.join(folder, ".now", "tools", "newer_tornado.py"),
          text.replace(there, "file://" + os.path.join(folder,
                                                       "pypi.json")))
    shutil.copy(os.path.join(HERE, "..", "Dockerfile"),
                os.path.join(folder, ".now", "Dockerfile"))
    calls, out = (os.path.join(folder, n) for n in ("calls", "out"))

    def go(step, **env):
        write(calls, "")
        write(out, "")
        r = run(step, folder, flow, PATH=os.path.join(folder, "bin") + ":"
                + os.environ["PATH"], CALLS=calls, GITHUB_OUTPUT=out,
                TOKEN="x", GITHUB_ACTOR="someone", GITHUB_REPOSITORY="a/b",
                IMAGE="ghcr.io/noon92/pushraker", HAS="tornado", **env)
        with open(out) as f, open(calls) as g:
            return r, f.read().strip(), g.read()
    for what, latest, beta, want in (
            ("both have it", "0.5.0=6.6.3", "0.5.1b1=6.6.3", "[]"),
            ("one is older", "0.5.0=6.6.2", "0.5.1b1=6.6.3", '["v0.5.0"]'),
            ("both are the same release", "0.5.0=6.6.2", "0.5.0=6.6.2",
             '["v0.5.0"]'),
            ("two releases", "0.5.0=6.6.2", "0.5.1b1=6.6.2",
             '["v0.5.0", "v0.5.1b1"]'),
            ("one kind of computer is older", "0.5.0=6.6.3 0.5.0=6.6.2",
             "0.5.0=6.6.3", '["v0.5.0"]'),
            ("no finished release yet, and it doesn't say", "none",
             "0.5.0b4=", '["v0.5.0b4"]')):
        r, got, _c = go("Which releases", DAILY="true", TAG="",
                        LATEST=latest, BETA=beta)
        check(f"{what}: {want}", r.returncode == 0 and got.splitlines() == [
            "tags=" + want, "tornado=6.6.3", "python=3.12"],
              (r.stdout, got))
    r, got, _c = go("Which releases", DAILY="true", TAG="", LATEST="broken",
                    BETA="0.5.0=6.6.2")
    check("the registry doesn't answer: red, nothing is built",
          r.returncode != 0 and not got, (r.stdout, got))
    for tag, good in (("v0.5.0", True), ("", True), ("v0.5.0b4", True),
                      ('x"]', False), ("main", False)):
        r, got, c = go("Which releases", DAILY="false", TAG=tag)
        check(f"asked for {tag or 'by a push'}: "
              f"{'that one' if good else 'refused'}", (
                  r.returncode == 0 and got == f'tags=["{tag}"]' if good
                  else r.returncode != 0 and not got) and not c,
              (r.stdout, got))
    r, _g, c = go("Build it", TAG="v0.5.0", ARCH="amd64", TRIED="6.6.2")
    check("another Tornado in it than the tests ran with: red",
          r.returncode != 0 and "6.6.2" in r.stdout, r.stdout)
    r, _g, c = go("Build it", TAG="v0.5.0", ARCH="amd64", TRIED="6.6.3")
    lines = c.splitlines()
    check("built anew, and its Tornado is on its label", r.returncode == 0
          and "--no-cache" in lines[0] and any(
              "--label tornado=6.6.3 -" in x and "0.5.0-amd64" in x
              for x in lines) and lines[-1]
          == "FROM ghcr.io/noon92/pushraker:0.5.0-amd64", (r.stdout, c))
    # The tests: those that the release has
    shutil.copytree(HERE, os.path.join(folder, ".now", "tests"),
                    ignore=lambda _d, names: [
                        n for n in names if n != "with_tornado.txt"])
    write(os.path.join(folder, "bin", "python"),
          '#!/bin/sh\necho "$*" >> "$CALLS"\n')
    os.chmod(os.path.join(folder, "bin", "python"), 0o755)
    r, _g, c = go("Tests that use Tornado")
    check("a release with none of them: red", r.returncode != 0 and not c,
          (r.stdout, c))
    for n in ("standalone", "elegoo", "other"):
        write(os.path.join(folder, "tests", f"test_{n}.py"), "")
    r, _g, c = go("Tests that use Tornado")
    check("the ones on the list that it has", r.returncode == 0
          and c.split()[-2:] == ["standalone", "elegoo"], (r.stdout, c))
    with open(os.path.join(HERE, "with_tornado.txt")) as f:
        names = [x for x in f.read().splitlines() if x[:1] != "#"]
    gone = [n for n in names if not os.path.isfile(
        os.path.join(HERE, f"test_{n}.py"))]
    check("every one on the list is here", len(names) > 5 and not gone, gone)
    with open(flow, encoding="utf-8") as f:
        text = f.read()
    check("only here, not in forks; every action by its commit",
          "github.event_name != 'schedule' || github.repository == "
          "'noon92/pushraker'" in text and all(
              re.search(r"@[0-9a-f]{40} ", x) for x in text.splitlines()
              if "uses:" in x))


if __name__ == "__main__":
    if os.name == "nt" or not shutil.which("bash") or \
            not shutil.which("git"):
        print("  skipped: no bash or git")
        sys.exit(0)
    test_version()
    test_notes()
    with tempfile.TemporaryDirectory() as tmp:
        test_image_names(tmp)
    test_newer_tornado()
    with tempfile.TemporaryDirectory() as tmp:
        test_daily(tmp)
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
