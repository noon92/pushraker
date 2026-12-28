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


if __name__ == "__main__":
    if os.name == "nt" or not shutil.which("bash") or \
            not shutil.which("git"):
        print("  skipped: no bash or git")
        sys.exit(0)
    test_version()
    test_notes()
    with tempfile.TemporaryDirectory() as tmp:
        test_image_names(tmp)
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
