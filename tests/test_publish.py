#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What GitHub runs when a release's tag is pushed (publish.yml): its own
scripts, run here in a made-up repository, with a stand-in for gh.

  python3 tests/test_publish.py
"""

import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import types

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOWS = os.path.join(HERE, "..", ".github", "workflows")
WORKFLOW = os.path.join(WORKFLOWS, "publish.yml")
DAILY = os.path.join(WORKFLOWS, "docker.yml")
RELEASE = os.path.join(WORKFLOWS, "docker_release.yml")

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
        check("...with how to install it, on a printer and standalone",
              "`pip install --upgrade pushraker`, then "
              "`python -m pushraker install`." in text
              and text.rstrip().endswith(
                  '`pip install --upgrade "pushraker[standalone]"`.'),
              text[-300:])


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
        r = run("Publish it", folder, RELEASE,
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
  "run "*) echo "tornado==6.6.3,pillow==12.1.0"; exit 0;;
  *" -") cat >> "$CALLS";;
esac
case "$say" in
  broken) echo "ERROR: 503" >&2; exit 1;;
  none) echo "ERROR: not found" >&2; exit 1;;
esac
for x in $say; do echo "$x"; done
"""


def condition(job, workflow):
    """A job's if:, as Python with ! && || in its words ("": none)."""
    with open(workflow, encoding="utf-8") as f:
        text = f.read().split(f"\n  {job}:\n", 1)[1]
    lines = re.split(r"\n  \w", text)[0].splitlines()
    for i, line in enumerate(lines):
        if not line.startswith("    if: "):
            continue
        said = line[8:]
        if said == ">-":
            said = " ".join(x.strip() for x in itertools.takewhile(
                lambda x: x.startswith("      "), lines[i + 1:]))
        said = re.sub(r"^\$\{\{ (.*) \}\}$", r"\1", said)
        return re.sub(r"!(?!=)", " not ", said).replace(
            "&&", "and").replace("||", "or").strip()
    return ""


def goes(job, workflow, needs=(), cancelled=False, **inputs):
    """Whether GitHub runs it. needs: {job before it: its result}."""
    needs = dict(needs)
    said = condition(job, workflow)
    if not re.search(r"\b(cancelled|always|failure|success)\(\)", said):
        # (as GitHub does where none of these is named)
        if cancelled or any(x != "success" for x in needs.values()):
            return False
    return bool(eval(said or "True", {
        "cancelled": lambda: cancelled, "always": lambda: True,
        "failure": lambda: "failure" in needs.values(),
        "success": lambda: not cancelled and all(
            x == "success" for x in needs.values()),
        "inputs": types.SimpleNamespace(**dict(
            {"tag": "v0.5.0", "packages": ""}, **inputs)),
        "needs": types.SimpleNamespace(**{
            k: types.SimpleNamespace(result=v) for k, v in needs.items()})}))


def test_published_when():
    print("When a release's image is built, and when it gets its names")
    new = "tornado==6.6.3"
    results = ("success", "failure", "cancelled", "skipped")
    check("the tests: only where there is something newer",
          goes("tests", RELEASE, packages=new)
          and not goes("tests", RELEASE))
    got = [(p, x) for p in ("", new) for x in results
           if goes("image", RELEASE, {"tests": x}, packages=p)]
    check("the image: once the tests have passed, or where there are none to "
          "run", got == [("", "success"), ("", "skipped"),
                         (new, "success")], got)
    got = [x for x in results if goes("together", RELEASE, {"image": x})]
    check("its names: only once it was built and tried for every kind of "
          "computer", got == ["success"], got)
    check("...never for a push", not goes("together", RELEASE, {
        "image": "success"}, tag=""))
    check("a run that is stopped goes no further", not any(
        goes(job, RELEASE, {before: "success"}, True) for job, before in (
            ("image", "tests"), ("together", "image"))))
    with open(RELEASE, encoding="utf-8") as f:
        text = f.read()
    check("each after the one before it", [
        re.search(rf"\n  {job}:\n    needs: (.*)", text)[1]
        for job in ("image", "together")] == ["tests", "image"])
    check("latest and beta each by its own result, both kinds of computer to "
          "the end", all("fail-fast: false\n      matrix:\n" in x
                         for x in (text, open(DAILY).read())))
    with open(DAILY, encoding="utf-8") as f:
        text = f.read()
    paths = re.search(r"paths:\n((?:      - .*\n)+)", text)[1].split()[1::2]
    gone = [x for x in paths if not os.path.exists(
        os.path.join(HERE, "..", x))]
    check("a push that changes any part of it tries it", {
        ".github/workflows/docker_release.yml", "tests/with_tornado.txt",
        "tools/newer_packages.py", "Dockerfile"} <= set(paths) and not gone,
        (paths, gone))
    names = [re.search(r"\n  HAS: (.*)", open(x).read())[1]
             for x in (DAILY, RELEASE)]
    check("one label for what is in it", names[0] == names[1], names)


def test_newer_packages():
    print("Is there a newer Tornado, Pillow or certifi")
    sys.path.insert(0, os.path.join(HERE, "..", "tools"))
    import newer_packages as nt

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
    new = "tornado==6.6.2,pillow==12.1.0,certifi==2026.11.12"
    got = nt.old([
        "0.5.0=" + new.replace("6.6.2", "6.6.1"), "0.5.1=" + new,
        "0.5.1b1=" + new.replace("6.6.2", "6.6.3"), "0.4.9=",
        "0.4.8=" + new.replace("12.1.0", "12.0.9"),
        "0.4.7=" + new.replace("2026.11.12", "2026.6.30"),
        "0.4.6=tornado==6.6.2"], new)
    check("the images that have an older one of them, or don't say",
          got == ["v0.5.0", "v0.4.9", "v0.4.8", "v0.4.7", "v0.4.6"], got)
    check("both names on one release: once", nt.old(
        ["0.5.0=tornado==6.6.1"] * 2, "tornado==6.6.2") == ["v0.5.0"])
    try:
        nt.old(['0.5.0"];x=6'], "tornado==6.6.2")
        e = None
    except ValueError as x:
        e = x
    check("a label that is no release: refused", e is not None)


def test_daily(folder):
    print("The Docker image, once a day")
    write(os.path.join(folder, "bin", "docker"), INSPECT)
    os.chmod(os.path.join(folder, "bin", "docker"), 0o755)
    ok = [{"yanked": False, "requires_python": ">=3.11"}]
    for name, versions in (("tornado", ("6.6.2", "6.6.3")),
                           ("pillow", ("12.0.0", "12.1.0")),
                           ("certifi", ("2026.11.12",))):
        write(os.path.join(folder, "pypi", name), json.dumps(
            {"releases": dict.fromkeys(versions, ok)}))
    with open(os.path.join(HERE, "..", "tools", "newer_packages.py"),
              encoding="utf-8") as f:
        text = f.read()
    there = "https://pypi.org/pypi/{}/json"
    assert there in text
    write(os.path.join(folder, ".now", "tools", "newer_packages.py"),
          text.replace(there, "file://" + os.path.join(
              folder, "pypi", "{}")))
    shutil.copy(os.path.join(HERE, "..", "Dockerfile"),
                os.path.join(folder, ".now", "Dockerfile"))
    calls, out = (os.path.join(folder, n) for n in ("calls", "out"))

    def go(step, flow=RELEASE, **env):
        write(calls, "")
        write(out, "")
        r = run(step, folder, flow, PATH=os.path.join(folder, "bin") + ":"
                + os.environ["PATH"], CALLS=calls, GITHUB_OUTPUT=out,
                TOKEN="x", GITHUB_ACTOR="someone", GITHUB_REPOSITORY="a/b",
                IMAGE="ghcr.io/noon92/pushraker", HAS="has", **env)
        with open(out) as f, open(calls) as g:
            return r, f.read().strip(), g.read()
    rest = ",pillow==12.1.0,certifi==2026.11.12"
    new, was = "tornado==6.6.3" + rest, "tornado==6.6.2" + rest
    for what, latest, beta, want in (
            ("both have it", f"0.5.0={new}", f"0.5.1b1={new}", "[]"),
            ("one is older", f"0.5.0={was}", f"0.5.1b1={new}", '["v0.5.0"]'),
            ("another Pillow", f"0.5.0={new}", "0.5.1b1=" + new.replace(
                "12.1.0", "12.0.0"), '["v0.5.1b1"]'),
            ("both are the same release", f"0.5.0={was}", f"0.5.0={was}",
             '["v0.5.0"]'),
            ("two releases", f"0.5.0={was}", f"0.5.1b1={was}",
             '["v0.5.0", "v0.5.1b1"]'),
            ("one kind of computer is older", f"0.5.0={new} 0.5.0={was}",
             f"0.5.0={new}", '["v0.5.0"]'),
            ("no finished release yet, and it doesn't say", "none",
             "0.5.0b4=", '["v0.5.0b4"]')):
        r, got, _c = go("Which releases", DAILY, DAILY="true", TAG="",
                        LATEST=latest, BETA=beta)
        check(f"{what}: {want}", r.returncode == 0 and got.splitlines() == [
            "tags=" + want, "packages=" + new, "python=3.12"],
              (r.stdout, got))
    r, got, _c = go("Which releases", DAILY, DAILY="true", TAG="", LATEST="broken",
                    BETA=f"0.5.0={was}")
    check("the registry doesn't answer: red, nothing is built",
          r.returncode != 0 and not got, (r.stdout, got))
    for tag, good in (("v0.5.0", True), ("", True), ("v0.5.0b4", True),
                      ('x"]', False), ("main", False)):
        r, got, c = go("Which releases", DAILY, DAILY="false", TAG=tag)
        check(f"asked for {tag or 'by a push'}: "
              f"{'that one' if good else 'refused'}", (
                  r.returncode == 0 and got == f'tags=["{tag}"]' if good
                  else r.returncode != 0 and not got) and not c,
              (r.stdout, got))
    r, _g, c = go("Build it", TAG="v0.5.0", ARCH="amd64", TRIED="tornado==6.6.2,pillow==12.1.0")
    check("something else in it than the tests ran with: red",
          r.returncode != 0 and "6.6.2" in r.stdout, r.stdout)
    r, _g, c = go("Build it", TAG="v0.5.0", ARCH="amd64", TRIED="tornado==6.6.3,pillow==12.1.0")
    lines = c.splitlines()
    check("built anew, and what it has is on its label", r.returncode == 0
          and "--no-cache" in lines[0] and any(
              "--label has=tornado==6.6.3,pillow==12.1.0 -" in x and "0.5.0-amd64" in x
              for x in lines) and lines[-1]
          == "FROM ghcr.io/noon92/pushraker:0.5.0-amd64", (r.stdout, c))
    # The tests: those that the release has
    shutil.copytree(HERE, os.path.join(folder, ".now", "tests"),
                    ignore=lambda _d, names: [
                        n for n in names if n != "with_tornado.txt"])
    write(os.path.join(folder, "bin", "python"),
          '#!/bin/sh\necho "$*" >> "$CALLS"\n')
    os.chmod(os.path.join(folder, "bin", "python"), 0o755)
    r, _g, c = go("Tests that use them")
    check("a release with none of them: red", r.returncode != 0 and not c,
          (r.stdout, c))
    for n in ("standalone", "elegoo", "other"):
        write(os.path.join(folder, "tests", f"test_{n}.py"), "")
    r, _g, c = go("Tests that use them")
    check("the ones on the list that it has", r.returncode == 0
          and c.split()[-2:] == ["standalone", "elegoo"], (r.stdout, c))
    with open(os.path.join(HERE, "with_tornado.txt")) as f:
        names = [x for x in f.read().splitlines() if x[:1] != "#"]
    gone = [n for n in names if not os.path.isfile(
        os.path.join(HERE, f"test_{n}.py"))]
    check("every one on the list is here", len(names) > 5 and not gone, gone)
    with open(DAILY, encoding="utf-8") as f:
        text = f.read()
    with open(RELEASE, encoding="utf-8") as f:
        more = f.read()
    check("only here, not in forks; every action by its commit",
          "github.event_name != 'schedule' || github.repository == "
          "'noon92/pushraker'" in text and all(
              re.search(r"@[0-9a-f]{40} ", x) for x in (text + more).splitlines()
              if "uses:" in x and "uses: ./" not in x))


if __name__ == "__main__":
    if os.name == "nt" or not shutil.which("bash") or \
            not shutil.which("git"):
        print("  skipped: no bash or git")
        sys.exit(0)
    test_version()
    test_notes()
    with tempfile.TemporaryDirectory() as tmp:
        test_image_names(tmp)
    test_newer_packages()
    test_published_when()
    with tempfile.TemporaryDirectory() as tmp:
        test_daily(tmp)
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
