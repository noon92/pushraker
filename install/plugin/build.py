#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Build the printer plugin: pushraker as one git repo that Kiln OS, Zmod
and the FLSUN T1 install and update the way they do their own plugins.

Those printers clone a plugin's repo whole and expect its files at the
repo's top (Kiln: plugin.json, plugin.cfg, moonraker.conf; Zmod:
<name>.cfg, install.sh), and Kiln has no pip, so the Python packages come
with it. This puts all of that in one folder, which the platforms workflow
commits to the plugin repo and tags with the release's version:

    python install/plugin/build.py --wheel dist/pushraker-0.4.3-py3-none-any.whl \\
        --out out --origin https://github.com/noon92/pushraker-install-plugins.git

The plugin's files:
    plugin.json plugin.cfg moonraker.conf     Kiln OS
    extras/pushraker_print_hooks.py           Kiln OS (bespok3d's copy)
    pushraker.cfg pushraker.moonraker.conf    Zmod
    install.sh uninstall.sh                   Zmod, FLSUN T1 (by platform)
    platform/zmod/ platform/flsun/            their scripts
    moonraker/components/pushraker.py         Kiln OS, Zmod: finds python/
    python/                                   pushraker + pure-Python deps

--no-deps leaves the dependencies out (tests, offline); --source DIR takes
the pushraker package from a source tree instead of a wheel.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))

# Apprise's requirements, plus requests'. Pillow and Jinja2 (pushraker's
# other two) come with Kiln's, Zmod's and the T1's Moonraker Python: they
# aren't pure Python, so they can't come from here anyway.
PURE = ["apprise", "requests", "urllib3", "certifi", "idna",
        "charset_normalizer", "click", "markdown", "requests_oauthlib",
        "oauthlib"]

# (source under install/plugin/, path in the plugin); executables keep +x
FILES = [
    ("common/install.sh", "install.sh"),
    ("common/uninstall.sh", "uninstall.sh"),
    ("common/moonraker/components/pushraker.py",
     "moonraker/components/pushraker.py"),
    ("kiln/plugin.json", "plugin.json"),
    ("kiln/plugin.cfg", "plugin.cfg"),
    ("kiln/moonraker.conf", "moonraker.conf"),
    ("zmod/pushraker.cfg", "pushraker.cfg"),
    ("zmod/pushraker.moonraker.conf", "pushraker.moonraker.conf"),
    ("zmod/install.sh", "platform/zmod/install.sh"),
    ("zmod/uninstall.sh", "platform/zmod/uninstall.sh"),
    ("zmod/pushraker_wrap.py", "platform/zmod/pushraker_wrap.py"),
    ("flsun/install.sh", "platform/flsun/install.sh"),
    ("flsun/sync.sh", "platform/flsun/sync.sh"),
    ("flsun/uninstall.sh", "platform/flsun/uninstall.sh"),
    ("flsun/pushraker.service", "platform/flsun/pushraker.service"),
    ("flsun/pushraker-plugin.conf", "platform/flsun/pushraker-plugin.conf"),
    ("plugin-README.md", "README.md"),
]
# From the repo itself (one copy to keep up to date)
REPO_FILES = [
    ("install/bespok3d/files/klipper/pushraker_print_hooks.py",
     "extras/pushraker_print_hooks.py"),
    ("LICENSE", "LICENSE"),
]
# Bundled extensions (no download on these printers): the Moonraker
# connector (pushraker's macros) and the harnesses of the printers they run
# on, at python/pushraker_extensions/<id>, checked against this version's
# checksums when loaded
BUNDLED = ["moonraker", "flashforge", "flsun_t1"]
DEFAULT_ORIGIN = "https://github.com/noon92/pushraker-install-plugins.git"


def pip(*args: str, env=None) -> None:
    cmd = [sys.executable, "-m", "pip", "--disable-pip-version-check",
           "-q", *args]
    print("+", " ".join(cmd[3:]))
    subprocess.run(cmd, check=True, env=env)


def clean(tree: str) -> None:
    """What doesn't belong on a printer: extensions built for this machine,
    caches, console scripts."""
    for root, dirs, files in os.walk(tree, topdown=False):
        for f in files:
            if f.endswith((".so", ".pyd", ".pyc")):
                os.remove(os.path.join(root, f))
        for d in dirs:
            if d == "__pycache__":
                shutil.rmtree(os.path.join(root, d))
    shutil.rmtree(os.path.join(tree, "bin"), ignore_errors=True)


def version_of(python_dir: str) -> str:
    ns: dict = {}
    with open(os.path.join(python_dir, "pushraker", "__init__.py")) as f:
        exec(f.read(), ns)
    return str(ns["__version__"])


def build(out: str, wheel: str = "", source: str = "", deps: bool = True,
          origin: str = DEFAULT_ORIGIN, version: str = "") -> str:
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(out)
    py = os.path.join(out, "python")
    os.makedirs(py)
    if wheel:
        with zipfile.ZipFile(wheel) as z:
            z.extractall(py)
    else:
        shutil.copytree(os.path.join(source or os.path.join(REPO, "src"),
                                     "pushraker"),
                        os.path.join(py, "pushraker"))
    if deps:
        pip("install", "--target", py, "--no-deps", "--only-binary=:all:",
            "--platform", "any", "--implementation", "py",
            "--python-version", "3.9", *PURE)
        # PyYAML (Apprise) has no pure wheel: built from source, C off
        env = dict(os.environ, PYYAML_FORCE_LIBYAML="0")
        pip("install", "--target", py, "--no-deps", "--no-binary", "pyyaml",
            "pyyaml", env=env)
    bundle(py)
    clean(py)
    version = version or version_of(py)
    for src, dst in FILES:
        copy(os.path.join(HERE, src), os.path.join(out, dst), version, origin)
    for src, dst in REPO_FILES:
        copy(os.path.join(REPO, src), os.path.join(out, dst), version, origin)
    # Kiln reads plugin.json's version; it must be the release's
    with open(os.path.join(out, "plugin.json")) as f:
        meta = json.load(f)
    assert meta["version"] == version, meta
    with open(os.path.join(out, "VERSION"), "w") as f:
        f.write(version + "\n")
    return version


def bundle(py: str) -> None:
    with open(os.path.join(py, "pushraker", "extensions.json")) as f:
        catalog = json.load(f)
    catalog = {e["id"]: e for e in catalog["extensions"]}
    for ext_id in BUNDLED:
        entry = catalog[ext_id]
        folder = "harnesses" if entry.get("kind") == "harness" else "plugins"
        dest = os.path.join(py, "pushraker_extensions", ext_id)
        for name in entry.get("files") or {}:
            os.makedirs(os.path.dirname(os.path.join(dest, name)),
                        exist_ok=True)
            shutil.copyfile(os.path.join(REPO, folder, ext_id, name),
                            os.path.join(dest, name))


def copy(src: str, dst: str, version: str, origin: str) -> None:
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(src, encoding="utf-8") as f:
        text = f.read()
    text = text.replace("@VERSION@", version).replace("@ORIGIN@", origin)
    with open(dst, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    if dst.endswith(".sh"):
        os.chmod(dst, 0o755)
    else:
        os.chmod(dst, 0o644)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--wheel", help="the release's pushraker wheel")
    src.add_argument("--source", nargs="?", const=os.path.join(REPO, "src"),
                     help="a source tree's src/ (default: this one)")
    p.add_argument("--out", required=True, help="the folder to build into "
                   "(emptied first)")
    p.add_argument("--origin", default=DEFAULT_ORIGIN,
                   help="the plugin repo's URL, for the update entries")
    p.add_argument("--no-deps", action="store_true",
                   help="leave out the pure-Python dependencies")
    a = p.parse_args(argv)
    v = build(a.out, wheel=a.wheel or "", source=a.source or "",
              deps=not a.no_deps, origin=a.origin)
    print(f"pushraker {v} printer plugin in {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
