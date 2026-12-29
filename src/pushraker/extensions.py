# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Harnesses (printers) and plugins (extra hardware, firmware add-ons):
which exist, which a printer needs, getting them, loading them.

They aren't in the PyPI package, so a printer only carries what it uses
(but for the Moonraker connector, which every printer uses: OWN_DIR).
The official ones live in pushraker's repository (harnesses/<id>/,
plugins/<id>/); extensions.json, built into each release
(tools/catalog.py), lists them with what they match and their files'
checksums. One a printer needs is downloaded from the repository at this
version's release tag and checked against those checksums before it is
written.

Third-party ones install from a GitHub repository by hand, at the user's
own risk: there is no checksum to hold them to.

Where they go: <data>/pushraker/extensions/<id>/ (official) and
<data>/pushraker/extensions/third_party/<id>/. A checkout of the repository
(development, the tests) loads the official ones from harnesses/ and
plugins/ directly; so does any folder named in PUSHRAKER_EXTENSIONS.

A harness module exports PRINTER: its printers.Printer subclass. A plugin
module exports whatever the core asks of that plugin (see the core's
calls to module()).
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from types import ModuleType
from typing import (Any, Callable, Dict, Iterable, Iterator, List, Optional,
                    Sequence, Set, Tuple)

from . import __version__, diskroom, i18n, putback, versions, wholefile
from .versions import newer

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOG_FILE = os.path.join(HERE, "extensions.json")
# A repository checkout: src/pushraker/ -> the repository's root
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
KINDS = {"harness": "harnesses", "plugin": "plugins"}
MANIFESTS = {"harness": "harness.json", "plugin": "plugin.json"}
# Official ones a firmware image ships with (installed at build time, see
# `python -m pushraker extensions install --install-dir`): used when they
# match this version's checksums, so an image works with no network
# A printer plugin's bundle (install/plugin: Kiln OS, Zmod, FLSUN T1) puts
# them beside the package, python/pushraker_extensions/<id>
SYSTEM_DIRS = ("/usr/local/share/pushraker/extensions",
               "/usr/share/pushraker/extensions",
               os.path.join(os.path.dirname(HERE), "pushraker_extensions"))
# In the package itself: the Moonraker connector (pyproject.toml). Without
# it an update left Pushraker waiting for a download
OWN_DIR = os.path.join(HERE, "connectors")
ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
RAW_URL = ("https://raw.githubusercontent.com/noon92/pushraker/{ref}/"
           "{folder}/{id}/{file}")
TIMEOUT = 15.
# ensure(): an extension that couldn't be downloaded isn't tried again for
# this long by the other printers that were waiting for it
DL_RETRY = 60.
# A plugin updated without a new Pushraker: the newest catalogue (this
# file, on GitHub), read by Check for updates and once a day. A plugin's
# entry may name the oldest Pushraker it works with ("requires_pushraker")
CATALOG_URL = ("https://raw.githubusercontent.com/noon92/pushraker/{ref}/"
               "src/pushraker/extensions.json")
MAX_CATALOG = 2 * 1024 * 1024
# Every version there has been, with the commit its files are at (tools/
# catalog.py keeps it): Settings › Install another version
HISTORY_URL = ("https://raw.githubusercontent.com/noon92/pushraker/{ref}/"
               "extensions-history.json")
MAX_HISTORY = 16 * 1024 * 1024
# In the install folder: the newest catalogue's plugins, the updates the
# user took, the plugins whose automatic check is off, what was notified
UPDATES_FILE = "_updates.json"
# What a plugin's settings hold that is secret (an access token): apart
# from the rest, for its owner's eyes only (mode 0600), never on a page,
# in a backup, a log or a diagnostics file. Beside the harnesses and
# plugins, outside printer_data/config, as pushraker.secrets is
SECRETS_FILE = "_plugins.secrets"
# Ids that can't be an extension's (folders of the install folder)
# Official plugins there are no longer, taken off an installation that
# still has them. bmcu (BMCU-Klipper): the BMCU is AFC's now.
# home_assistant: the MQTT destination does it
RETIRED = ("bmcu", "home_assistant")
RESERVED = {"third_party"}
# A third-party repository's files, unpacked, at most
MAX_UNPACKED = 20 * 1024 * 1024
# A third-party repository's download, at most
MAX_REPO_BYTES = 5 * 1024 * 1024
# An official one with more than this to download says how far it is
# (Registry.downloading); a smaller one is there at once
SHOWN_FROM = 200 * 1024
# Files and folders in one (thousands of empty ones are a few KB packed)
MAX_ENTRIES = 5000
GITHUB_RE = re.compile(
    r"^https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)"
    r"(?:\.git)?(?:/tree/([^/?#]+))?/?$")

log = logging.getLogger(__name__)


# A harness's connector, as its row's tag names it (Plugins and harnesses)
CONNECTOR_LABELS = {"moonraker": "Klipper", "bambu": "Bambu",
                    "elegoo": "Elegoo", "anycubic": "Anycubic",
                    "marlin": "Marlin", "prusa": "Prusa"}
# A plugin's program built for each kind of computer (a manifest's
# "builds": the FFmpeg plugin): release assets, gzipped, checked against
# the manifest's checksums
RELEASE_URL = ("https://github.com/noon92/pushraker/releases/download/"
               "{tag}/{file}")
MAX_BUILD = 64 * 1024 * 1024
# The kinds of computer, as the builds are named, and how they're shown
BUILD_NAMES = {"x86_64": "x86-64", "aarch64": "64-bit ARM",
               "armv7": "32-bit ARM v7", "armv6": "32-bit ARM v6",
               "riscv64": "RISC-V 64", "mipsel": "MIPS",
               "darwin-arm64": "macOS (Apple silicon)",
               "darwin-x86_64": "macOS (Intel)",
               "windows-x86_64": "Windows (64-bit)"}


def build_key() -> str:
    """This computer's kind, as the builds are named ("" when none fits):
    its system (Linux, macOS, Windows), then what Python itself runs as
    (a 32-bit system on a 64-bit ARM board is armv7). Linux's are named
    by processor alone."""
    import platform
    import struct
    m = platform.machine().lower()
    bits = struct.calcsize("P") * 8
    if sys.platform == "darwin":
        if bits != 64:
            return ""
        return "darwin-arm64" if m in ("arm64", "aarch64") \
            else "darwin-x86_64" if m in ("x86_64", "amd64") else ""
    if sys.platform.startswith(("win", "cygwin", "msys")):
        return "windows-x86_64" if m in ("x86_64", "amd64") \
            and bits == 64 else ""
    if not sys.platform.startswith("linux"):
        return ""
    if m in ("x86_64", "amd64"):
        return "x86_64" if bits == 64 else ""
    if m in ("aarch64", "arm64", "armv8l", "armv8b"):
        return "aarch64" if bits == 64 else "armv7"
    if m.startswith("armv7"):
        return "armv7"
    if m.startswith("armv6"):
        return "armv6"
    if m == "riscv64":
        return "riscv64" if bits == 64 else ""
    if m.startswith("mips") and sys.byteorder == "little" and bits == 32:
        return "mipsel"
    return ""


def build_name(key: str) -> str:
    return BUILD_NAMES.get(key, key or i18n.t("srv.ext.this_computer"))


class Replaces(RuntimeError):
    """A third-party harness or plugin has an official one's id: asked
    about first (it takes that one's place)."""

    def __init__(self, ext_id: str, name: str, current: str = "") -> None:
        super().__init__(i18n.t(
            "srv.ext.replaces" if current else "srv.ext.replaces_own",
            id=repr(ext_id), name=current or name))
        # current: someone else's version already in its place
        self.ext_id, self.name, self.current = ext_id, name, current


def refs(version: str = __version__, first: str = "") -> List[str]:
    """Where this version's official extensions are on GitHub: its release
    tag (a test build, 0.4.3+test2, uses its release's), then main. A
    test build from a branch names that branch first (extensions.json's
    "ref", set by tools/catalog.py --ref). The checksums decide whether
    what's there is right."""
    out = [first] if first else []
    return out + ["v" + version.split("+")[0], "main"]


# Every link to the docs that Pushraker shows: written as main's, in the
# pages and here, and made this build's by docs_address
DOCS_MAIN = "https://github.com/noon92/pushraker/blob/main/"


def docs_address(path: str, ref: Optional[str] = None) -> str:
    """A file of the repository, as a link for this build: on a build from
    a branch (the catalogue's "ref": given, or read) that branch's, since
    main doesn't have its new pages yet; else main's. Not the release
    tag's: main keeps every address a release ever linked to
    (tests/test_old_addresses.py), with the docs' later corrections, and a
    plugin updated since can have a page the tag hasn't."""
    ref = catalog_ref() if ref is None else ref
    return DOCS_MAIN.replace("/main/", f"/{ref or 'main'}/") + path


def docs_links(html: str) -> str:
    """The pages' guide links for this build."""
    return html.replace(DOCS_MAIN, docs_address(""))


def catalog_ref(path: str = CATALOG_FILE) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return str(json.load(f).get("ref") or "")
    except (OSError, ValueError):
        return ""


def _for_this_python(folder: str) -> bool:
    """Whether the compiled parts of the packages in a folder (if any) are
    for the Python that runs: "...cpython-312-...so", "...cp312-...pyd"."""
    ours = "%d%d" % sys.version_info[:2]
    for _at, _dirs, names in os.walk(folder):
        for name in names:
            m = re.search(r"\.(?:cpython-|cp)(\d+)[\w-]*\.(?:so|pyd)$", name)
            if m:
                return m.group(1) == ours
    return True


def load_catalog(path: str = CATALOG_FILE) -> Dict[str, Dict[str, Any]]:
    """The official harnesses and plugins: id -> manifest, plus "files"
    ({file: sha256}) and "size"."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    out = {}
    for entry in data.get("extensions") or []:
        if isinstance(entry, dict) and ID_RE.match(str(entry.get("id"))):
            out[entry["id"]] = entry
    return out


def matches(manifest: Dict[str, Any], objects: Sequence[str],
            on_printer: bool = True) -> bool:
    """Whether a manifest's "match" says it's needed: objects_any (one of
    these Klipper objects), objects_all (all of them), paths_any (one of
    these files or folders exists: only on the printer itself). Several
    keys must all hold; no keys: never (installed by hand only), nor one
    that can't be read (someone else's manifest: it must not stop
    Pushraker from loading, or the page it's removed on)."""
    try:
        return _matches(manifest, objects, on_printer)
    except (TypeError, ValueError, AttributeError):
        return False


def _matches(manifest: Dict[str, Any], objects: Sequence[str],
             on_printer: bool) -> bool:
    m = manifest.get("match") or {}
    if not m:
        return False
    objs = set(objects)
    ok = []
    if m.get("objects_any"):
        ok.append(any(o in objs for o in m["objects_any"]))
    if m.get("objects_all"):
        ok.append(all(o in objs for o in m["objects_all"]))
    if m.get("object_prefixes_any"):
        ok.append(any(o.startswith(tuple(m["object_prefixes_any"]))
                      for o in objs))
    if m.get("paths_any"):
        ok.append(on_printer and any(os.path.exists(p)
                                     for p in m["paths_any"]))
    if not ok:
        return False
    # Within "match", a manifest may ask for any of its tests rather than
    # all ("any": true): the FLSUN's save_variables or Zmod's folder
    return any(ok) if m.get("any") else all(ok)


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _dev_dirs() -> List[str]:
    """Folders holding harnesses/ and plugins/ to load from as they are:
    PUSHRAKER_EXTENSIONS (os.pathsep-separated), then a repository
    checkout this package is part of."""
    out = [d for d in os.environ.get("PUSHRAKER_EXTENSIONS", "").split(
        os.pathsep) if d]
    if os.path.isdir(os.path.join(REPO_ROOT, "harnesses")) and \
            os.path.isfile(os.path.join(REPO_ROOT, "pyproject.toml")):
        out.append(REPO_ROOT)
    return out


# When pushraker doesn't know where to keep downloads (shouldn't happen:
# the component or the standalone host sets it on start)
NO_FOLDER = "srv.ext.no_folder"
# A folder an install is writing, and how old (seconds) one is that a
# power cut left behind
PART = ".part-"
PART_AGE = 3600.


# In an installed extension's folder: its files' checksums as installed
AS_INSTALLED = ".installed.json"


def _no_net(e: BaseException) -> Any:
    """Why a download failed, for people: no internet has its own words
    (a server that answers with an error says what)."""
    return i18n.t("srv.ext.no_net") if isinstance(
        e, OSError) and not isinstance(e, urllib.error.HTTPError) else e


class Registry:
    """What's installed, what's needed, and the loaded modules. One per
    process: the code is the same whichever printer uses it."""

    def __init__(self, install_dir: Optional[str] = None,
                 catalog: Optional[Dict[str, Dict[str, Any]]] = None,
                 version: str = __version__, dev: bool = True,
                 opener: Any = None) -> None:
        self.install_dir = install_dir
        # Load from a repository checkout when there is one (False: only
        # what's installed, as on a printer)
        self.dev = dev
        # urllib.request.urlopen, or a stand-in (the tests)
        self.opener = opener
        self.catalog = load_catalog() if catalog is None else catalog
        # As this Pushraker came with (self.catalog: with the plugin
        # updates the user took since, _adopt)
        self.bundled = dict(self.catalog)
        self.version = version
        self.ref = catalog_ref() if catalog is None else ""
        self._modules: Dict[str, ModuleType] = {}
        # The plugins turned off (Settings › Enable plugin); None: not read
        self._disabled: Optional[Set[str]] = None
        self._failed: Dict[str, str] = {}
        # pylib()'s first folder: whether this Python can use it
        self._pylib_fits: Dict[str, bool] = {}
        # Installed for an earlier version, and this version's copy isn't
        # here yet (offline after an upgrade): used meanwhile
        self._stale: Dict[str, bool] = {}
        self._stale_said: Set[str] = set()
        # What is installed and the catalogue: read, changed and written
        # under it (standalone: several printers at once). Never held
        # through a download by ensure(), which every printer's start
        # runs: those take the extension's own lock (_dl_locks), so that
        # one server that doesn't answer keeps nothing else waiting
        self._lock = threading.RLock()
        self._dl_locks: Dict[str, Any] = {}
        # A download that just failed (when, why): not tried again by
        # the next printer that was waiting for it
        self._dl_failed: Dict[str, Tuple[float, str]] = {}
        # A large one being downloaded: how much of it is here, 0 to 1
        self.downloading: Dict[str, float] = {}
        # Folders an extension had before it was one (codemirror.take_over):
        # they go with it
        self.former: Dict[str, Set[str]] = {}
        # Packages that failed to install: not tried again before this
        self._req_retry: Dict[str, float] = {}
        # Runs pip (the tests replace it)
        self.pip: Any = None

    # -- where things are --

    def configure(self, install_dir: str) -> None:
        if install_dir != self.install_dir:
            self.install_dir = install_dir
            self._disabled = None
        # (before anything reads what's installed; not while an install
        # is between its two renames. Never waited for: this runs on the
        # event loop, on a printer Moonraker's, and an install can hold
        # the lock through a whole download. Left for the next time then)
        if self._lock.acquire(blocking=False):
            try:
                self._leftovers(install_dir)
            finally:
                self._lock.release()
        self._adopt()
        lib = self.pylib()
        if lib and lib not in sys.path:
            sys.path.append(lib)

    @staticmethod
    def _on_trial() -> bool:
        """The version before this one is still kept beside it (putback.py's
        copy, or install.py's lib.old), to come back if this one doesn't
        work."""
        site = os.path.dirname(HERE)
        return os.path.isdir(os.path.join(site, putback.FOLDER)) or \
            os.path.isdir(site + ".old")

    def _leftovers(self, install_dir: str) -> None:
        # (at the start after: the version before, put back, needs them)
        for ext_id in RETIRED if not self._on_trial() else ():
            # A plugin there is no longer: its files would only lie there
            d = os.path.join(install_dir or "", ext_id)
            if install_dir and os.path.isdir(d) and \
                    ext_id not in self.bundled:
                shutil.rmtree(d, ignore_errors=True)
                shutil.rmtree(d + ".old", ignore_errors=True)
                logging.info("[pushraker] plugin %s: no longer part of "
                             "Pushraker, removed", ext_id)
            if install_dir and ext_id not in self.bundled and \
                    not os.path.isdir(self._third_dir(ext_id) or ""):
                # (its settings and its password with it, as when it is
                # uninstalled; not those of somebody else's by that name)
                try:
                    self._forget_versions(ext_id)
                except OSError:
                    pass            # (a full disk: at the next start)
        for base in (install_dir, self._third_dir()):
            try:
                for name in os.listdir(base or ""):
                    if name.startswith(PART):
                        self._drop_part(os.path.join(base or "", name))
                        continue
                    if not name.endswith(".old"):
                        continue
                    dest = os.path.join(base or "", name[:-4])
                    if os.path.exists(dest):
                        # A leftover beside the one in place: gone (a
                        # plugin removed later came back from it)
                        shutil.rmtree(dest + ".old", ignore_errors=True)
                    else:
                        self._put_back(dest)
            except OSError:
                pass

    def pylib(self) -> Optional[str]:
        """Where Python packages a harness needs off the printer go
        (standalone_requires); kept with the harnesses, so they outlast a
        new Docker container. Their compiled parts are for one version of
        Python: after an upgrade of it they go in a folder of its own,
        where they are installed again."""
        if not self.install_dir:
            return None
        first = os.path.join(self.install_dir, "_python")
        if first not in self._pylib_fits:
            self._pylib_fits[first] = _for_this_python(first)
        own = first + "-%d.%d" % sys.version_info[:2]
        return first if self._pylib_fits[first] and \
            not os.path.isdir(own) else own

    def _official_dir(self, ext_id: str) -> Optional[str]:
        return os.path.join(self.install_dir, ext_id) \
            if self.install_dir else None

    def _third_dir(self, ext_id: str = "") -> Optional[str]:
        if not self.install_dir:
            return None
        base = os.path.join(self.install_dir, "third_party")
        return os.path.join(base, ext_id) if ext_id else base

    def third_party(self) -> Dict[str, Dict[str, Any]]:
        """Installed third-party extensions: id -> manifest (with
        "source")."""
        out: Dict[str, Dict[str, Any]] = {}
        base = self._third_dir()
        if not base or not os.path.isdir(base):
            return out
        for ext_id in sorted(os.listdir(base)):
            folder = os.path.join(base, ext_id)
            man = _read_manifest(folder)
            if man and man.get("id") == ext_id:
                try:
                    with open(os.path.join(folder, ".source.json")) as f:
                        man["source"] = json.load(f)
                except (OSError, ValueError):
                    man["source"] = {}
                man["third_party"] = True
                out[ext_id] = man
        return out

    def plugin_ids(self) -> List[str]:
        """Every plugin's id, official and third-party."""
        return sorted({i for i, e in self.catalog.items()
                       if e.get("kind") == "plugin"}
                      | set(self.third_party()))

    def macro_file(self) -> str:
        """The print-end macros (pushraker.cfg) for a Klipper printer: a
        file of the Moonraker connector's, which is downloaded first when
        it isn't here (blocking)."""
        d = self.location("moonraker")
        if d is None:
            self.install("moonraker", [])
            d = self.location("moonraker")
        if d is None or not os.path.isfile(os.path.join(d, "pushraker.cfg")):
            raise RuntimeError(i18n.t("srv.ext.no_connector"))
        return os.path.join(d, "pushraker.cfg")

    def location(self, ext_id: str) -> Optional[str]:
        """The folder an extension loads from, or None when it isn't
        there. An official one of an older version counts too; one whose
        files changed since it was installed doesn't."""
        entry = self.catalog.get(ext_id)
        if entry and self.custom(ext_id):
            # Someone else's version, replacing ours (Third-party)
            return self._third_dir(ext_id)
        if entry:
            folder = KINDS.get(entry.get("kind"), "")
            for root in (_dev_dirs() if self.dev else []):
                d = os.path.join(root, folder, ext_id)
                if os.path.isdir(d):
                    return d
            for base in SYSTEM_DIRS + (OWN_DIR,):
                d = os.path.join(base, ext_id)
                if os.path.isdir(d) and self._verified(entry, d):
                    return d
            d = self._official_dir(ext_id)
            if d and self._verified(entry, d):
                return d
            # The package's own, whatever the catalogue says: it came with
            # this very version. Then an earlier version's copy
            own = os.path.join(OWN_DIR, ext_id)
            if os.path.isfile(os.path.join(own, "__init__.py")):
                return own
            if d and self._whole(ext_id, d):
                # An older version than this Pushraker's: it works, and is
                # used until the newer one is here (missing() asks for it)
                self._stale[ext_id] = True
                return d
            return None
        d = self._third_dir(ext_id)
        if d and os.path.isfile(os.path.join(d, "__init__.py")):
            return d
        return None

    def _whole(self, ext_id: str, folder: str) -> bool:
        """An installed official extension is as it was installed: its
        files' checksums, noted then (AS_INSTALLED). One from before they
        were noted: that it's there."""
        if not os.path.isfile(os.path.join(folder, "__init__.py")):
            return False
        try:
            with open(os.path.join(folder, AS_INSTALLED),
                      encoding="utf-8") as f:
                files = json.load(f)
        except (OSError, ValueError):
            return not os.path.exists(os.path.join(folder, AS_INSTALLED))
        return isinstance(files, dict) and self._verified(
            {"files": files}, folder)

    def _verified(self, entry: Dict[str, Any], folder: str) -> bool:
        files = entry.get("files") or {}
        if not files:
            return False
        try:
            return all(_sha256(os.path.join(folder, name)) == digest
                       for name, digest in files.items())
        except OSError:
            return False

    def installed(self, ext_id: str) -> bool:
        return self.location(ext_id) is not None

    # -- what's needed --

    def wanted(self, objects: Sequence[str],
               on_printer: bool = True) -> List[str]:
        """The official extensions this printer matches, harnesses first."""
        found = [i for i, e in self.catalog.items()
                 if matches(e, objects, on_printer)]
        return sorted(found, key=lambda i: (
            self.catalog[i].get("kind") != "harness", i))

    def _read_json(self, name: str, default: Any) -> Any:
        p = os.path.join(self.install_dir, name) if self.install_dir \
            else None
        try:
            with open(p) as f:          # type: ignore[arg-type]
                got = json.load(f)
            return got if isinstance(got, type(default)) else default
        except (OSError, TypeError, ValueError):
            return default

    def _write_json(self, name: str, data: Any) -> None:
        """Whole or not at all (a temporary file, then renamed): never a
        half-written file another thread could read."""
        if not self.install_dir:
            return
        p = os.path.join(self.install_dir, name)
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p + ".tmp", "w") as f:
                json.dump(data, f)
            os.replace(p + ".tmp", p)
        except OSError as e:
            log.warning("[pushraker] %s: %s", p, i18n.in_english(e))

    def hardware_new(self, key: str, ids: Optional[Sequence[str]],
                     unasked: Sequence[str] = ()) -> List[str]:
        """Plugin ids whose hardware a printer (key) has now and didn't
        have when last seen (kept in hardware.json: what it has now, so
        hardware that goes and comes back is new again). A printer not
        seen before: recorded, nothing new (onboarding asked about it)
        but `unasked`, the ones onboarding couldn't have asked about.
        ids None: the printer removed, forgotten."""
        # (each printer's ready runs this in a thread, all at once at
        # start: read, change and write under the lock)
        with self._lock:
            seen = self._read_json("hardware.json", {})
            was = seen.get(key)
            if ids is None:
                seen.pop(key, None)
                new: List[str] = []
            else:
                now = sorted({str(i) for i in ids})
                new = [i for i in now if i not in was] \
                    if isinstance(was, list) else \
                    [i for i in now if i in set(unasked)]
                seen[key] = now
            if seen.get(key) != was:
                self._write_json("hardware.json", seen)
        return new

    def hardware_decline(self, key: str, ext_id: str, on: bool) -> None:
        """A plugin removed from a printer on purpose (on: True), or put
        back: its hardware isn't reported as new while it's declined."""
        with self._lock:
            seen = self._read_json("hardware.json", {})
            got = seen.get("_declined")
            declined = got if isinstance(got, dict) else {}
            mine = set(declined.get(key) or [])
            was = set(mine)
            (mine.add if on else mine.discard)(str(ext_id))
            if mine != was:
                declined[key] = sorted(mine)
                seen["_declined"] = declined
                self._write_json("hardware.json", seen)

    def hardware_declined(self, key: str) -> List[str]:
        got = self._read_json("hardware.json", {}).get("_declined")
        return list((got if isinstance(got, dict) else {}).get(key) or [])

    def suggestions(self, objects: Sequence[str],
                    on_printer: bool = True) -> List[Dict[str, Any]]:
        """The official plugins for hardware these objects show (not
        HelixScreen: a screen, found its own way), each {"id", "name",
        "installed", "docs"}: what onboarding a printer offers, and what's
        reported as new hardware later."""
        try:
            return [{"id": i, "name": str(self.catalog[i].get("name") or i),
                     "installed": bool(self.installed(i)),
                     "docs": _docs_url(self.catalog[i], False, self.ref)}
                    for i in self.wanted(objects, on_printer)
                    if self.catalog[i].get("kind") == "plugin"
                    and self.catalog[i].get("match")
                    and i != "helixscreen"
                    # (turned off on purpose: not offered)
                    and not self.disabled(i)
                    # One for every printer, already here: nothing to add
                    and not (self.catalog[i].get("global")
                             and self.installed(i))]
        except Exception:
            return []

    def missing(self, objects: Sequence[str],
                on_printer: bool = True) -> List[str]:
        """What this printer matches and doesn't have. Harnesses (the
        printer the user chose) are downloaded; a plugin only when the user
        installed it before (this version's copy replaces an older one).
        Nothing else is put on anyone's machine without their asking: the
        page suggests it instead."""
        no = self.declined()
        out = []
        # (one for every printer, such as FFmpeg, goes by a camera, not by
        # what Klipper has: one that's installed is kept up all the same)
        shared = [i for i, e in self.catalog.items()
                  if e.get("global") and self._had(i)]
        for i in dict.fromkeys(self.wanted(objects, on_printer) + shared):
            # (an earlier version's copy, used because this version's
            # couldn't be downloaded, is still to get: tried again)
            if (self.installed(i) and not self._stale.get(i)) or i in no:
                continue
            if self.catalog[i].get("kind") == "plugin" and not self._had(i):
                continue
            out.append(i)
        return out

    def stale(self, ext_id: str) -> bool:
        """Running an earlier version's copy, this version's not
        downloaded yet (it works; it's tried again)."""
        return bool(self._stale.get(ext_id))

    def use_earlier(self, ext_id: str) -> bool:
        """An earlier version's copy, where there is one, used until this
        version's is here. Whether there is one."""
        if not self._had(ext_id):
            return False
        if not self._stale.get(ext_id):
            self._stale[ext_id] = True
            self.forget(ext_id)
        return True

    def _had(self, ext_id: str) -> bool:
        """An earlier version of this official extension is here (the user
        installed it)."""
        d = self._official_dir(ext_id)
        return bool(d) and os.path.isfile(os.path.join(d, "__init__.py"))

    def user_installed(self, ext_id: str) -> bool:
        """Installed here by the user (a checkout's own copy isn't)."""
        return self._had(ext_id)

    def suggested(self, objects: Sequence[str],
                  on_printer: bool = True) -> List[Dict[str, str]]:
        """Plugins for hardware this printer has that aren't installed:
        for the page to suggest (never downloaded unasked)."""
        return [{"id": i, "name": str(self.catalog[i].get("name") or i)}
                for i in self.wanted(objects, on_printer)
                if self.catalog[i].get("kind") == "plugin"
                and self.catalog[i].get("match")
                and not self.installed(i)]

    def _declined_path(self) -> Optional[str]:
        return os.path.join(self.install_dir, "declined.json") \
            if self.install_dir else None

    def declined(self) -> List[str]:
        p = self._declined_path()
        try:
            with open(p) as f:          # type: ignore[arg-type]
                got = json.load(f)
            return [str(x) for x in got] if isinstance(got, list) else []
        except (OSError, TypeError, ValueError):
            return []

    def _set_declined(self, ext_id: str, on: bool) -> None:
        p = self._declined_path()
        if not p:
            return
        # (read, changed and written as one, the new file put in place
        # whole: two at once, or the power going, never emptied it)
        with self._lock:
            now = set(self.declined())
            if (ext_id in now) == on:
                return
            now = now | {ext_id} if on else now - {ext_id}
            try:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                tmp = p + ".tmp"
                with open(tmp, "w") as f:
                    json.dump(sorted(now), f)
                os.replace(tmp, p)
            except OSError as e:
                log.warning("[pushraker] %s: %s", p, i18n.in_english(e))

    def banner(self, current: Sequence[str], close: bool = False
               ) -> List[str]:
        """The "hardware found, plugin not installed" banner, closed once
        per install: the keys (plugin@printer) closed, of those still
        found (one no longer found is forgotten, so it shows again if the
        hardware comes back). close: all of current are closed now."""
        with self._lock:
            was = {str(x) for x in self._read_json("banner.json", [])}
            now = {str(x)[:200] for x in list(current)[:200]}
            closed = now if close else was & now
            if closed != was:
                self._write_json("banner.json", sorted(closed))
        return sorted(closed)

    # -- getting them --

    def install(self, ext_id: str, log_lines: Optional[List[str]] = None
                ) -> None:
        """Download an official extension at this version, check every
        file, put it in place. Blocking (network); a failure leaves what
        was there. (Asked for: no longer declined.)"""
        self._set_declined(ext_id, False)
        # (no lock here: _install takes what it needs)
        self._install(ext_id, log_lines)

    def _install(self, ext_id: str, log_lines: Optional[List[str]] = None,
                 entry: Optional[Dict[str, Any]] = None,
                 missing: bool = False) -> bool:
        """entry: the catalogue entry to install when it isn't the
        catalogue's yet (an update: the catalogue changes once the files
        are in place, so the installed version reads as installed while
        the new one downloads). missing: ensure()'s, which several
        printers' starts ask for at once: the first downloads it and the
        others find it there (False); one that couldn't be had isn't
        waited for again by each of them.

        The registry's lock only puts the files in place. ensure()'s
        downloads have the extension's own lock around both, and nothing
        that holds the registry's lock ever waits for that one."""
        lines = log_lines if log_lines is not None else []
        entry = entry or self.catalog.get(ext_id)
        if not entry:
            raise RuntimeError(i18n.t("srv.ext.unknown", id=f'{ext_id!r}'))
        if not self.install_dir:
            raise RuntimeError(i18n.t(NO_FOLDER))
        # (nothing downloaded to a disk that is almost full)
        diskroom.need(self.install_dir)
        folder = KINDS[entry["kind"]]
        for name in entry.get("files") or {}:
            # From a downloaded list: never outside its folder
            parts = str(name).replace("\\", "/").split("/")
            if not name or str(name).startswith("/") or ".." in parts \
                    or any(not p for p in parts):
                raise RuntimeError(i18n.t("srv.ext.file_name", id=ext_id,
                                          file=f'{name!r}'))
        if not missing:
            got, program = self._download(ext_id, entry, folder, lines)
            self._place(ext_id, entry, got, program, lines)
            return True
        with self._lock:
            dl = self._dl_locks.setdefault(ext_id, threading.Lock())
        with dl:
            # (waited for another printer's download of it)
            if self.installed(ext_id) and not self._stale.get(ext_id):
                return False
            failed = self._dl_failed.get(ext_id)
            if failed and time.monotonic() - failed[0] < DL_RETRY:
                raise RuntimeError(failed[1])
            try:
                got, program = self._download(ext_id, entry, folder, lines)
                self._dl_failed.pop(ext_id, None)
            except Exception as e:
                self._dl_failed[ext_id] = (time.monotonic(), str(e))
                raise
            self._place(ext_id, entry, got, program, lines)
        return True

    def _place(self, ext_id: str, entry: Dict[str, Any],
               got: Dict[str, bytes], program: Optional[Tuple[str, bytes]],
               lines: List[str]) -> None:
        """Downloaded files put in place, under the registry's lock."""
        with self._lock:
            self._replace(ext_id, self._official_dir(ext_id), got)
            if program is not None:
                os.chmod(os.path.join(self._official_dir(ext_id) or "",
                                      program[0]), 0o755)
            self._stale.pop(ext_id, None)
        # (with its version: the same line ends an update)
        lines.append(i18n.t("srv.ext.installed", name=(
            f"{entry.get('name', ext_id)} "
            f"{entry.get('version') or ''}").rstrip()))

    def _download(self, ext_id: str, entry: Dict[str, Any], folder: str,
                  lines: List[str]
                  ) -> Tuple[Dict[str, bytes], Optional[Tuple[str, bytes]]]:
        """An extension's files, each checked, and its program if it has
        one. Blocking (network); the registry's lock isn't needed."""
        got: Dict[str, bytes] = {}
        hist: List[Dict[str, Any]] = []
        for name, digest in sorted((entry.get("files") or {}).items()):
            data = None
            # Another version (its commit); an update the user took
            # (where the newest catalogue is)
            for ref in ([entry["commit"]] if entry.get("commit")
                        else [self.ref or "main"] if entry.get("adopted")
                        else refs(self.version, self.ref)):
                if not ref:
                    continue
                url = RAW_URL.format(ref=ref, folder=folder, id=ext_id,
                                     file=name)
                # (each file's address in the log, not the console: the
                # console stays short, docs/design.md)
                log.debug("downloading %s", url)
                try:
                    with (self.opener or urllib.request.urlopen)(
                            url, timeout=TIMEOUT) as r:
                        body = self._read(ext_id, r,
                                          int(entry.get("size") or 0))
                except urllib.error.HTTPError as e:
                    if e.code == 404:
                        log.debug("not there (404): %s", url)
                        continue
                    raise RuntimeError(i18n.t("srv.ext.failed", why=_no_net(e))) from None
                except Exception as e:
                    raise RuntimeError(i18n.t("srv.ext.failed", why=_no_net(e))) from None
                if hashlib.sha256(body).hexdigest() == digest:
                    data = body
                    break
                log.debug("checksum doesn't match this version: %s; "
                          "trying the next place", url)
            if data is None:
                # Last: where the version history says this version is (a
                # test build's own version, or one no tag has)
                commit = self._commit_of(ext_id, entry, hist)
                if commit:
                    url = RAW_URL.format(ref=commit, folder=folder,
                                         id=ext_id, file=name)
                    log.debug("downloading %s", url)
                    try:
                        with (self.opener or urllib.request.urlopen)(
                                url, timeout=TIMEOUT) as r:
                            body = self._read(ext_id, r,
                                              int(entry.get("size") or 0))
                        if hashlib.sha256(body).hexdigest() == digest:
                            data = body
                    except Exception:
                        pass
            if data is None:
                raise RuntimeError(i18n.t(
                    "srv.ext.no_copy", file=f"{ext_id}/{name}",
                    name=entry.get("name") or ext_id,
                    version=entry.get("version") or ""))
            got[name] = data
        log.info("%s: checksums OK (%d files)", ext_id, len(got))
        got[AS_INSTALLED] = json.dumps(
            {k: hashlib.sha256(v).hexdigest() for k, v in got.items()},
            sort_keys=True).encode()
        # A program built for this kind of computer (the FFmpeg plugin)
        program = self._build(ext_id, entry, lines) \
            if entry.get("builds") is not None else None
        if program is not None:
            got[program[0]] = program[1]
        return got, program

    def _read(self, ext_id: str, r: Any, size: int) -> bytes:
        """One file of an extension of this size in all, no more than an
        honest one has; how far it is noted when that takes a while."""
        most = size * 2 + 65536
        if size < SHOWN_FROM:
            return bytes(r.read(most))
        body = b""
        try:
            while len(body) < most:
                piece = r.read(min(16384, most - len(body)))
                if not piece:
                    break
                body += piece
                self.downloading[ext_id] = min(1., len(body) / size)
        finally:
            self.downloading.pop(ext_id, None)
        return body

    def _build(self, ext_id: str, entry: Dict[str, Any],
               lines: List[str]) -> Tuple[str, bytes]:
        """The manifest's build for this computer, downloaded from its
        release and checked: ("bin/<program>", its bytes)."""
        import gzip
        key = build_key()
        b = (entry.get("builds") or {}).get(key)
        name = str(entry.get("name") or ext_id)
        if not isinstance(b, dict) or not b.get("file"):
            raise RuntimeError(i18n.t(
                "srv.ext.no_build", name=name, computer=build_name(key),
                system=f"{sys.platform}, {__import__('platform').machine()}"))
        url = RELEASE_URL.format(tag=entry.get("release") or "",
                                 file=b["file"])
        log.debug("downloading %s", url)
        try:
            with (self.opener or urllib.request.urlopen)(
                    url, timeout=TIMEOUT * 4) as r:
                body = r.read(MAX_BUILD + 1)
        except Exception as e:
            raise RuntimeError(i18n.t("srv.ext.failed", why=_no_net(e))) from None
        out = self._unpacked(ext_id, entry, b, body)
        lines.append(i18n.t("srv.ext.build", name=name,
                            computer=build_name(key)))
        return out

    @staticmethod
    def _unpacked(ext_id: str, entry: Dict[str, Any], b: Dict[str, Any],
                  body: bytes) -> Tuple[str, bytes]:
        """A build's release file, checked and unpacked."""
        import gzip
        name = str(entry.get("name") or ext_id)
        if len(body) > MAX_BUILD or \
                hashlib.sha256(body).hexdigest() != b.get("sha256"):
            raise RuntimeError(i18n.t("srv.ext.build_checksum", name=name,
                                      computer=build_name(build_key())))
        data = gzip.decompress(body)
        # (a plain file name: never a path out of the plugin's folder)
        program = os.path.basename(str(b.get("program") or ext_id).replace(
            "\\", "/")) or ext_id
        return "bin/" + program, data

    def install_files(self, ext_id: str, source_dir: str) -> None:
        """An official extension from a folder at hand (a firmware image
        built offline: `python -m pushraker extensions install ID
        --from DIR`), held to the same checksums."""
        entry = self.catalog.get(ext_id)
        if not entry:
            raise RuntimeError(i18n.t("srv.ext.unknown", id=f'{ext_id!r}'))
        got = {}
        for name, digest in (entry.get("files") or {}).items():
            with open(os.path.join(source_dir, name), "rb") as f:
                data = f.read()
            if hashlib.sha256(data).hexdigest() != digest:
                raise RuntimeError(i18n.t("srv.ext.checksum", file=name,
                                          version=self.version))
            got[name] = data
        program = None
        if entry.get("builds") is not None:
            # Its program for this computer: the release's file, put in
            # the same folder (checked like a downloaded one)
            b = (entry.get("builds") or {}).get(build_key()) or {}
            try:
                with open(os.path.join(source_dir, os.path.basename(
                        str(b.get("file") or "-"))), "rb") as f:
                    body = f.read(MAX_BUILD + 1)
            except OSError:
                raise RuntimeError(
                    f"{entry.get('name', ext_id)}: its program for "
                    f"{build_name(build_key())} ({b.get('file') or 'none'}"
                    f") isn't in {source_dir}") from None
            program = self._unpacked(ext_id, entry, b, body)
            got[program[0]] = program[1]
        self._replace(ext_id, self._official_dir(ext_id), got)
        if program is not None:
            os.chmod(os.path.join(self._official_dir(ext_id) or "",
                                  program[0]), 0o755)

    def put(self, ext_id: str, files: Dict[str, bytes]) -> None:
        """An official extension from files that are here already, with
        their checksums (AS_INSTALLED): an earlier version of it."""
        with self._lock:
            self._set_declined(ext_id, False)
            self._replace(ext_id, self._official_dir(ext_id), files)

    def _stop(self, ext_id: str) -> None:
        """What a plugin still runs ends (FFmpeg's live video): it is
        turned off, uninstalled or replaced. forget() has to follow."""
        stop = getattr(self._modules.get(ext_id), "turned_off", None)
        if stop is not None:
            try:
                stop()
            except Exception:
                log.exception("[pushraker] ending what %s runs", ext_id)

    def _replace(self, ext_id: str, dest: Optional[str],
                 files: Dict[str, bytes]) -> None:
        """An extension's files put in place of those that are there."""
        self._stop(ext_id)
        try:
            self._write(dest, files)
        finally:
            self.forget(ext_id)     # (loaded afresh, the old ones too)

    def _write(self, dest: Optional[str], files: Dict[str, bytes]) -> None:
        if not dest:
            raise RuntimeError(i18n.t(NO_FOLDER))
        parent = os.path.dirname(dest)
        os.makedirs(parent, exist_ok=True)
        tmp = tempfile.mkdtemp(prefix=PART, dir=parent)
        try:
            # mkdtemp makes it owner-only (0700): readable by everyone, as
            # any installed package is, or Klipper (often another user than
            # the installer) can't open the macro file inside
            os.chmod(tmp, 0o755)
            for name, data in files.items():
                path = os.path.join(tmp, name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(data)
                    # On the disk before it replaces the version that was
                    # there: a printer switched off seconds after an update
                    # otherwise comes back with empty files and no earlier
                    # version to fall back on
                    f.flush()
                    os.fsync(f.fileno())
            old = dest + ".old"
            self._put_back(dest)
            shutil.rmtree(old, ignore_errors=True)
            if os.path.exists(dest):
                os.replace(dest, old)
            try:
                os.replace(tmp, dest)
            except Exception:
                self._put_back(dest)
                raise
            shutil.rmtree(old, ignore_errors=True)
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            raise

    @staticmethod
    def _drop_part(folder: str) -> None:
        """An install a power cut stopped while writing its files: they go
        (unless they're recent: another program may be installing now)."""
        try:
            recent = abs(time.time() - os.path.getmtime(folder)) < PART_AGE
        except OSError:
            return
        if not recent:
            shutil.rmtree(folder, ignore_errors=True)

    @staticmethod
    def _put_back(dest: str) -> None:
        """An install stopped between its two renames (a power cut, a full
        disk) left the version that was there as <id>.old and nothing in
        its place: back where it was."""
        old = dest + ".old"
        try:
            if os.path.isdir(old) and not os.path.exists(dest):
                os.replace(old, dest)
        except OSError:
            pass

    def ensure(self, objects: Sequence[str], on_printer: bool = True,
               log_lines: Optional[List[str]] = None,
               extra: Sequence[str] = (),
               harnesses: bool = True) -> List[str]:
        """Install the official extensions this printer needs that aren't
        there (or are from another version). Blocking. Returns the ids
        installed; one that fails is logged and skipped (the printer then
        works as a generic one, without it). harnesses=False: plugins
        only (the user chose no printer harness)."""
        done = []
        with self._lock:
            todo = [i for i in self.missing(objects, on_printer)
                    if harnesses or self.catalog[i].get("kind") != "harness"
                    ] + [
                i for i in extra if i in self.catalog
                and (not self.installed(i) or self._stale.get(i))]
            todo = list(dict.fromkeys(todo))
            # (an earlier version's copy: used from now on, not only once
            # the download failed, which can take minutes)
            for ext_id in todo:
                self.use_earlier(ext_id)
        # (the downloads without the registry's lock: see __init__)
        for ext_id in todo:
            lines: List[str] = []
            try:
                # (or another printer's download, waited for, just
                # brought it: this printer has to be picked again too)
                if self._install(ext_id, lines, missing=True) or (
                        self.installed(ext_id)
                        and not self._stale.get(ext_id)):
                    done.append(ext_id)
            except Exception as e:
                if self._stale.get(ext_id):
                    # An earlier version's copy: better than none
                    # (said once, not at every retry)
                    if ext_id not in self._stale_said:
                        self._stale_said.add(ext_id)
                        log.warning(
                            "[pushraker] %s: this version's copy "
                            "couldn't be downloaded (%s); using the "
                            "one installed before", ext_id, i18n.in_english(e))
                else:
                    log.warning("[pushraker] %s not installed: %s",
                                ext_id, i18n.in_english(e))
            if log_lines is not None:
                log_lines.extend(lines)
        return done

    def ensure_requirements(self, objects: Sequence[str],
                            on_printer: bool = True,
                            extra: Sequence[str] = ()) -> List[str]:
        """Off the printer only: the Python packages the harnesses and
        plugins this printer uses need there (a manifest's
        standalone_requires: [{"pip": spec, "import": module}], e.g. the
        Creality Hi's aiortc for its camera's WebRTC), installed into
        pylib(). Never on a printer. Returns the specs installed."""
        if on_printer or not self.install_dir:
            return []
        done: List[str] = []
        for ext_id in list(dict.fromkeys(
                list(self.wanted(objects, on_printer)) + list(extra))):
            done += self.requirements_for(ext_id)
        return done

    def requirements_for(self, ext_id: str,
                         log_lines: Optional[List[str]] = None,
                         force: bool = False) -> List[str]:
        """One extension's off-printer packages (standalone_requires),
        installed now; part of installing it off the printer. `force`: try
        again even within the hour after a failure."""
        lines = log_lines if log_lines is not None else []
        if not self.install_dir:
            return []
        man = self.manifest(ext_id) or {}
        done: List[str] = []
        for req in man.get("standalone_requires") or []:
            spec, name = str(req.get("pip") or ""), \
                str(req.get("import") or "")
            here = importlib.util.find_spec(name) if name else None
            if not spec or not name or here is not None and not getattr(
                    here.loader, "stand_in", False):
                continue
            if not force and time.time() < self._req_retry.get(spec, 0):
                continue
            lib = self.pylib()
            os.makedirs(lib, exist_ok=True)
            lines.append(i18n.t("srv.ext.need", name=spec))
            cmd = [sys.executable, "-m", "pip", "install",
                   "--disable-pip-version-check", "--progress-bar", "off",
                   "--target", lib, spec]
            try:
                if self.pip is not None:
                    ok = self.pip(cmd)
                else:
                    from . import lowprio
                    r = subprocess.run(
                        cmd, stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT, timeout=900,
                        **lowprio.started())
                    out = r.stdout.decode("utf-8", "replace").splitlines()
                    lines.extend("  " + x for x in out
                                 if x.strip() and not x.startswith(
                                     ("  Using cached", "Requirement")))
                    ok = r.returncode == 0
            except Exception as e:
                lines.append(i18n.t("srv.ext.need_failed", why=e))
                ok = False
            if ok:
                importlib.invalidate_caches()
                if lib not in sys.path:
                    sys.path.append(lib)
                done.append(spec)
                first = os.path.join(self.install_dir, "_python")
                if not self._pylib_fits.get(first, True):
                    # (what the Python before used)
                    shutil.rmtree(first, ignore_errors=True)
                lines.append(i18n.t("srv.ext.need_done", name=spec))
                log.info("[pushraker] installed %s for %s", spec, ext_id)
            else:
                self._req_retry[spec] = time.time() + 3600
                lines.append(i18n.t("srv.ext.need_missing", name=spec))
                log.warning("[pushraker] %s (for %s) not installed",
                            spec, ext_id)
        return done

    def install_repo(self, url: str, opener: Any = None,
                     replace: bool = False) -> List[str]:
        """Third-party harnesses and plugins from a GitHub repository (its
        default branch, or /tree/<ref>): every harness.json or plugin.json
        at its root or one folder down (harnesses/<id>/, plugins/<id>/).
        No checksum: at the user's own risk. Returns the ids installed."""
        m = GITHUB_RE.match(url.strip())
        if not m:
            raise RuntimeError(i18n.t("srv.ext.repo.address"))
        owner, repo, ref = m.group(1), m.group(2), m.group(3) or "HEAD"
        src = f"https://codeload.github.com/{owner}/{repo}/tar.gz/{ref}"
        opener = opener or self.opener or urllib.request.urlopen
        diskroom.need(self.install_dir or "")
        try:
            with opener(src, timeout=TIMEOUT) as r:
                blob = r.read(MAX_REPO_BYTES + 1)
        except Exception as e:
            raise RuntimeError(i18n.t("srv.ext.failed", why=_no_net(e))) from None
        if len(blob) > MAX_REPO_BYTES:
            raise RuntimeError(i18n.t("srv.ext.repo.big"))
        return self._install_third(blob, _safe_extract,
                                   {"url": url.strip(), "ref": ref},
                                   replace)

    def install_upload(self, blob: bytes, name: str,
                       replace: bool = False) -> List[str]:
        """Third-party harnesses and plugins from a .zip the user chose
        (Plugins › Upload): laid out as a repository (harness.json or
        plugin.json at its root or one folder down). A printer's
        connector never comes this way. At the user's own risk."""
        diskroom.need(self.install_dir or "")
        if len(blob) > MAX_REPO_BYTES:
            raise RuntimeError(i18n.t("srv.ext.file_big"))
        if not blob.startswith(b"PK"):
            raise RuntimeError(i18n.t("srv.ext.file_zip"))
        return self._install_third(blob, _safe_unzip,
                                   {"file": os.path.basename(name)[:120]},
                                   replace)

    def _install_third(self, blob: bytes, extract: Callable[..., None],
                       source: Dict[str, Any], replace: bool = False
                       ) -> List[str]:
        base = self._third_dir()
        if not base:
            raise RuntimeError(i18n.t(NO_FOLDER))
        with self._lock, tempfile.TemporaryDirectory() as tmp:
            extract(blob, tmp)
            # Not the user's: what a Mac's "Compress" adds beside them
            tops = [t for t in os.listdir(tmp) if t != "__MACOSX"]
            root = os.path.join(tmp, tops[0]) if len(tops) == 1 else tmp
            found = _find_manifests(root)
            if not found:
                raise RuntimeError(i18n.t("srv.ext.third.none"))
            installed = []
            # All of them checked before any is installed: never half
            for folder, man in found:
                ext_id = man["id"]
                if ext_id in RESERVED:
                    raise RuntimeError(i18n.t("srv.ext.third.id",
                                              id=f'{ext_id!r}'))
                if ext_id in self.catalog and \
                        not self.updatable(self.catalog[ext_id]):
                    # A connector: only Pushraker's own, ever
                    raise RuntimeError(i18n.t("srv.ext.third.connector",
                                              id=f'{ext_id!r}'))
                if ext_id in self.catalog and not replace:
                    # Asked first: it takes the official one's place
                    now = self.manifest(ext_id) if self.custom(ext_id) \
                        else None
                    raise Replaces(ext_id, str(self.catalog[ext_id].get(
                        "name") or ext_id), "{} {}".format(
                            now.get("name") or ext_id,
                            now.get("version") or "").strip()
                        if now else "")
                if man.get("connector") == ext_id:
                    # How Pushraker talks to a kind of printer: only the
                    # official ones
                    raise RuntimeError(i18n.t("srv.ext.third.connector",
                                              id=f'{ext_id!r}'))
            for folder, man in found:
                ext_id = man["id"]
                files = {}
                for dirpath, _dirs, names in os.walk(folder):
                    for name in names:
                        p = os.path.join(dirpath, name)
                        rel = os.path.relpath(p, folder)
                        with open(p, "rb") as f:
                            files[rel] = f.read()
                files[".source.json"] = json.dumps(dict(
                    source, installed=int(time.time()))).encode()
                self._replace(ext_id, os.path.join(base, ext_id), files)
                installed.append(ext_id)
            return installed

    # -- plugin updates (without a new Pushraker) --

    def _state(self) -> Dict[str, Any]:
        try:
            with open(os.path.join(self.install_dir or "", UPDATES_FILE),
                      encoding="utf-8") as f:
                st = json.load(f)
            return st if isinstance(st, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self, st: Dict[str, Any]) -> None:
        if not self.install_dir:
            return
        os.makedirs(self.install_dir, exist_ok=True)
        path = os.path.join(self.install_dir, UPDATES_FILE)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(st, f)
        os.replace(path + ".tmp", path)

    @staticmethod
    def updatable(entry: Any) -> bool:
        """Updated without a new Pushraker: plugins and harnesses. Never
        a connector (the layer that talks to the printer: it's Pushraker's
        own, and changes only with Pushraker)."""
        return isinstance(entry, dict) and (
            entry.get("kind") == "plugin"
            or (entry.get("kind") == "harness"
                and entry.get("connector") != entry.get("id")))

    def compatible(self, entry: Dict[str, Any]) -> bool:
        """This Pushraker is new enough for a plugin's entry."""
        need = str(entry.get("requires_pushraker") or "")
        try:
            return not need or versions.key(need) <= versions.key(
                self.version)
        except ValueError:
            return False

    def _adopt(self) -> None:
        """self.catalog: as bundled, with each plugin update the user took
        that's still newer than this Pushraker's own copy."""
        st = self._state()
        took = st.get("adopted") or {}
        held = st.get("held") or {}
        for ext_id, entry in self.bundled.items():
            h = held.get(ext_id)
            if self.updatable(h) and self.updatable(entry) and \
                    h.get("kind") == entry.get("kind") and \
                    self.compatible(h):
                # Another version the user chose: kept until they let go
                self.catalog[ext_id] = dict(h, adopted=True, held=True)
                continue
            new = took.get(ext_id)
            try:
                use = self.updatable(new) and self.updatable(entry) \
                    and new.get("kind") == entry.get("kind") \
                    and newer(new.get("version"), entry.get("version")) \
                    and self.compatible(new)
            except ValueError:
                use = False
            self.catalog[ext_id] = dict(new, adopted=True) if use else entry

    def updates(self) -> List[Dict[str, Any]]:
        """Installed plugins with a newer version in the newest catalogue
        read: {id, name, current, latest, requires, ok (this Pushraker is
        new enough)}."""
        latest = self._state().get("latest") or {}
        out = []
        for ext_id, entry in self.catalog.items():
            new = latest.get(ext_id)
            if not self.updatable(entry) or not self.updatable(new) \
                    or not self.installed(ext_id) or self.custom(ext_id):
                continue
            try:
                if not newer(new.get("version"), entry.get("version")):
                    continue
            except ValueError:
                continue
            out.append({"id": ext_id, "name": entry.get("name") or ext_id,
                        "kind": entry.get("kind"),
                        # Another version the user chose and holds
                        "held": bool(entry.get("held")),
                        "current": str(entry.get("version") or ""),
                        "latest": str(new.get("version") or ""),
                        "requires": str(new.get("requires_pushraker") or ""),
                        "ok": self.compatible(new)})
        return out

    def checked(self) -> float:
        """When the newest catalogue was last read (0: never)."""
        try:
            return float(self._state().get("checked") or 0)
        except (TypeError, ValueError):
            return 0.

    def check_updates(self) -> List[Dict[str, Any]]:
        """Read the newest catalogue (blocking, network), keep its plugins,
        and say what's newer (updates())."""
        url = CATALOG_URL.format(ref=self.ref or "main")
        try:
            with (self.opener or urllib.request.urlopen)(
                    url, timeout=TIMEOUT) as r:
                raw = r.read(MAX_CATALOG + 1)
        except Exception as e:
            raise RuntimeError(i18n.t("srv.ext.check.failed", why=_no_net(e))) from None
        if len(raw) > MAX_CATALOG:
            raise RuntimeError(i18n.t("srv.ext.check.large"))
        try:
            data = json.loads(raw.decode("utf-8"))
            found = {e["id"]: e for e in data.get("extensions") or []
                     if self.updatable(e)
                     and ID_RE.match(str(e.get("id")))
                     and e["id"] in self.bundled}
        except (ValueError, KeyError, AttributeError):
            raise RuntimeError(i18n.t("srv.ext.check.odd")) \
                from None
        with self._lock:
            st = self._state()
            st["latest"] = found
            st["checked"] = time.time()
            self._save_state(st)
        return self.updates()

    def update(self, ext_id: str, log_lines: Optional[List[str]] = None
               ) -> None:
        """An installed plugin to the newest catalogue's version: its files
        downloaded and checked against that catalogue's checksums. A
        failure leaves the version that was there. Blocking."""
        new = (self._state().get("latest") or {}).get(ext_id)
        old = self.catalog.get(ext_id)
        if not self.updatable(new) or not self.updatable(old) or \
                new.get("kind") != old.get("kind"):
            raise RuntimeError(i18n.t("srv.ext.update.none", id=ext_id))
        if not newer(new.get("version"), old.get("version")):
            raise RuntimeError(i18n.t("srv.ext.update.current",
                                      name=old.get('name', ext_id)))
        if not self.compatible(new):
            raise RuntimeError(
                i18n.t("srv.ext.update.needs", name=new.get('name', ext_id),
                       version=new.get('version'),
                       pushraker=new.get('requires_pushraker')))
        with self._lock:
            entry = dict(new, adopted=True)
            self._install(ext_id, log_lines, entry)
            self.catalog[ext_id] = entry
            st = self._state()
            st.setdefault("adopted", {})[ext_id] = new
            (st.get("held") or {}).pop(ext_id, None)
            self._save_state(st)

    def _commit_of(self, ext_id: str, entry: Dict[str, Any],
                   cache: Optional[List[Dict[str, Any]]] = None) -> str:
        """The commit the version history has for this version of ext_id
        with these files ("" when it can't be read). cache: the history,
        read once for a whole install."""
        if entry.get("commit"):
            return ""
        try:
            if cache is not None and not cache:
                cache.extend(self._history() or [{}])
            for v in (cache if cache is not None else self._history()):
                if not v:
                    continue
                if v["id"] == ext_id and v.get("files") == entry.get(
                        "files"):
                    return str(v["commit"])
        except Exception:
            pass
        return ""

    def _history(self) -> List[Dict[str, Any]]:
        url = HISTORY_URL.format(ref=self.ref or "main")
        try:
            with (self.opener or urllib.request.urlopen)(
                    url, timeout=TIMEOUT) as r:
                raw = r.read(MAX_HISTORY + 1)
        except Exception as e:
            raise RuntimeError(i18n.t("srv.ext.versions.failed", why=_no_net(e))) from None
        if len(raw) > MAX_HISTORY:
            raise RuntimeError(i18n.t("srv.ext.versions.large"))
        try:
            return [v for v in json.loads(raw.decode("utf-8"))["versions"]
                    if self.updatable(v) and v.get("commit")
                    and ID_RE.match(str(v.get("id")))]
        except (ValueError, KeyError, TypeError):
            raise RuntimeError(i18n.t("srv.ext.versions.odd")) from None

    def versions(self, ext_id: str) -> List[Dict[str, Any]]:
        """Every version of an official harness or plugin there has been,
        newest first (blocking, network): {version, made_for, requires,
        ok, current}."""
        now = str((self.catalog.get(ext_id) or {}).get("version") or "")
        out = []
        for v in self._history():
            if v["id"] != ext_id:
                continue
            out.append({"version": str(v.get("version") or ""),
                        "made_for": str(v.get("made_for") or ""),
                        "requires": str(v.get("requires_pushraker") or ""),
                        "ok": self.compatible(v),
                        "current": str(v.get("version")) == now
                        and not self.custom(ext_id)})
        out.sort(key=lambda v: versions.order(v["version"]), reverse=True)
        return out

    def install_version(self, ext_id: str, version: str,
                        log_lines: Optional[List[str]] = None) -> None:
        """Another version of an official harness or plugin, from its
        commit, checked against the history's checksums, and held there
        (no update notifications for it) until the user lets go."""
        old = self.catalog.get(ext_id)
        if not self.updatable(old):
            raise RuntimeError(i18n.t("srv.ext.versions.none", id=ext_id))
        pick = next((v for v in self._history() if v["id"] == ext_id
                     and str(v.get("version")) == str(version)), None)
        if pick is None or pick.get("kind") != old.get("kind"):
            raise RuntimeError(i18n.t("srv.ext.versions.unlisted",
                                      name=old.get('name', ext_id),
                                      version=version))
        if not self.compatible(pick):
            raise RuntimeError(
                i18n.t("srv.ext.versions.needs", name=pick.get('name', ext_id),
                       version=version,
                       pushraker=pick.get('requires_pushraker')))
        # The newest there is (of every version known, Pushraker's own
        # and the newest list's too): not held, updates go on
        known = [str(v.get("version")) for v in self._history()
                 if v["id"] == ext_id]
        known += [str((self.bundled.get(ext_id) or {}).get("version") or "0"),
                  str(((self._state().get("latest") or {}).get(ext_id) or {})
                      .get("version") or "0")]
        if not any(newer(k, version) for k in known):
            st = self._state()
            if ext_id in (st.get("held") or {}):
                self.release(ext_id, log_lines)
                if str(self.catalog[ext_id].get("version")) == str(version):
                    return
            with self._lock:
                self.catalog[ext_id] = dict(pick, adopted=True)
                try:
                    self._install(ext_id, log_lines)
                except Exception:
                    self.catalog[ext_id] = old
                    raise
                st = self._state()
                st.setdefault("adopted", {})[ext_id] = pick
                (st.get("held") or {}).pop(ext_id, None)
                self._save_state(st)
            return
        with self._lock:
            self.catalog[ext_id] = dict(pick, adopted=True, held=True)
            try:
                self._install(ext_id, log_lines)
            except Exception:
                self.catalog[ext_id] = old
                raise
            st = self._state()
            st.setdefault("held", {})[ext_id] = pick
            (st.get("adopted") or {}).pop(ext_id, None)
            self._save_state(st)

    def release(self, ext_id: str,
                log_lines: Optional[List[str]] = None) -> None:
        """Back from a held version: Pushraker's own (or the newest the
        user took), downloaded as for an install."""
        with self._lock:
            st = self._state()
            if ext_id not in (st.get("held") or {}):
                raise RuntimeError(i18n.t("srv.ext.versions.not_held",
                                          id=ext_id))
            was = self.catalog.get(ext_id)
            st["held"].pop(ext_id)
            # The newest known: an update read by Check for updates, when
            # it's newer than Pushraker's own and this Pushraker can use it
            new = (st.get("latest") or {}).get(ext_id)
            own = self.bundled.get(ext_id) or {}
            try:
                take = self.updatable(new) and self.compatible(new) and \
                    newer(new.get("version"), own.get("version"))
            except ValueError:
                take = False
            if take:
                st.setdefault("adopted", {})[ext_id] = new
            self._save_state(st)
            self._adopt()
            try:
                self._install(ext_id, log_lines)
            except Exception:
                st["held"][ext_id] = {k: v for k, v in (was or {}).items()
                                      if k not in ("adopted", "held")}
                self._save_state(st)
                self._adopt()
                raise

    def auto(self, ext_id: str) -> bool:
        """A plugin's own "Automatically check for updates" (on unless
        turned off)."""
        return ext_id not in (self._state().get("auto_off") or [])

    def set_auto(self, ext_id: str, on: bool) -> None:
        with self._lock:
            st = self._state()
            off = [i for i in st.get("auto_off") or [] if i != ext_id]
            if not on:
                off.append(ext_id)
            st["auto_off"] = off
            self._save_state(st)

    def can_disable(self, ext_id: str) -> bool:
        """A plugin that does something here. Not HelixScreen: it only
        puts Pushraker on a printer's screen."""
        return ext_id != "helixscreen" and \
            (self.manifest(ext_id) or {}).get("kind") == "plugin"

    def disabled(self, ext_id: str) -> bool:
        """Turned off by the user (Enable plugin): installed, with all its
        settings, but as if it weren't there."""
        if self._disabled is None:
            off = self._state().get("disabled")
            self._disabled = {str(i) for i in off} \
                if isinstance(off, list) else set()
        return ext_id in self._disabled and self.can_disable(ext_id)

    def set_enabled(self, ext_id: str, on: bool) -> None:
        if not self.installed(ext_id) or not self.can_disable(ext_id):
            raise RuntimeError(i18n.t("srv.ext.no_switch", id=ext_id))
        with self._lock:
            st = self._state()
            off = [i for i in st.get("disabled") or [] if i != ext_id]
            st["disabled"] = off if on else off + [ext_id]
            self._save_state(st)
            self._disabled = None
        if not on:
            self._stop(ext_id)
        self.forget(ext_id)

    def options(self, ext_id: str) -> Dict[str, Any]:
        """A plugin's own settings (its manifest's "options"), as chosen,
        else their defaults. A secret one is always "" here (secret())."""
        man = self.manifest(ext_id) or self.catalog.get(ext_id) or {}
        chosen = (self._state().get("options") or {}).get(ext_id) or {}
        return {str(o.get("id")): "" if o.get("type") == "secret"
                else chosen.get(str(o.get("id")), o.get("default"))
                for o in man.get("options") or [] if o.get("id")}

    def secret(self, ext_id: str, key: str) -> str:
        """A plugin's secret setting ("": none stored)."""
        return str((self._secrets().get(ext_id) or {}).get(key) or "")

    def _secrets(self) -> Dict[str, Dict[str, str]]:
        got = self._read_json(SECRETS_FILE, {})
        return {k: v for k, v in got.items() if isinstance(v, dict)}

    def _save_secrets(self, all_: Dict[str, Dict[str, str]]) -> None:
        """Whole or not at all, never readable by others; no file when
        there is nothing to keep."""
        if not self.install_dir:
            return
        path = os.path.join(self.install_dir, SECRETS_FILE)
        if not any(all_.values()):
            if os.path.exists(path):
                os.remove(path)
            return
        os.makedirs(self.install_dir, exist_ok=True)
        tmp = path + ".tmp"
        if os.path.exists(tmp):
            os.remove(tmp)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(all_, f)
            wholefile.to_disk(f)
        os.replace(tmp, path)

    def set_option(self, ext_id: str, key: str, value: Any) -> None:
        """One of a plugin's own settings chosen (its Settings). Only one
        its manifest declares; a yes/no one stored as true or false."""
        man = self.manifest(ext_id) or self.catalog.get(ext_id) or {}
        decl = {str(o.get("id")): o for o in man.get("options") or []}
        if key not in decl:
            raise RuntimeError(i18n.t("srv.ext.no_option", id=ext_id,
                                      setting=key))
        kind = decl[key].get("type", "bool")
        if kind == "bool":
            value = bool(value)
        elif kind in ("address", "secret"):
            # (as the plugin itself wants it; what it can't use is refused)
            clean = getattr(self.module(ext_id), "clean_option", None)
            value = clean(key, value) if clean else str(value or "").strip()
        elif kind == "own":
            value = str(value or "")[:253]
        elif kind == "printers":
            # {printer: which of the server's it is}: only what is named
            # changes
            value = {str(k)[:80]: v for k, v in value.items()
                     if v == "none" or isinstance(v, int)
                     and not isinstance(v, bool) or v == ""} \
                if isinstance(value, dict) else {}
        with self._lock:
            if kind == "secret":
                every = self._secrets()
                own = {k: v for k, v in (every.get(ext_id) or {}).items()
                       if k != key}
                every[ext_id] = dict(own, **({key: value} if value else {}))
                self._save_secrets(every)
                return
            st = self._state()
            opts = dict(st.get("options") or {})
            mine = dict(opts.get(ext_id) or {})
            if kind == "address" and value != (
                    mine.get(key) or decl[key].get("default") or ""):
                # Another server: what was entered for the one before (its
                # token, which of its printers is which) stays behind
                every = self._secrets()
                if every.pop(ext_id, None):
                    self._save_secrets(every)
                for k, o in decl.items():
                    if o.get("type") == "printers":
                        mine.pop(k, None)
            elif kind == "printers":
                value = {k: v for k, v in dict(
                    mine.get(key) or {}, **value).items() if v != ""}
            mine[key] = value
            if value == decl[key].get("default"):
                # (at its default: follows a later version's)
                del mine[key]
            opts[ext_id] = mine
            st["options"] = opts
            self._save_state(st)

    def unnotified(self) -> List[Dict[str, Any]]:
        """Updates not notified yet, of plugins and harnesses whose
        automatic check is on (mark_notified once one has gone out: one
        notification for each update)."""
        told = self._state().get("notified") or {}
        return [u for u in self.updates()
                if self.auto(u["id"]) and not u["held"]
                and told.get(u["id"]) != u["latest"]]

    def mark_notified(self, ext_id: str, version: str) -> None:
        with self._lock:
            st = self._state()
            st.setdefault("notified", {})[ext_id] = version
            self._save_state(st)

    def _forget_versions(self, ext_id: str) -> None:
        """Removed: its held, taken and notified versions and its own
        settings forgotten, so an install later starts from Pushraker's
        own."""
        with self._lock:
            st = self._state()
            hit = False
            for k in ("held", "adopted", "notified", "options"):
                if ext_id in (st.get(k) or {}):
                    st[k].pop(ext_id)
                    hit = True
            if ext_id in (st.get("disabled") or []):
                st["disabled"] = [i for i in st["disabled"] if i != ext_id]
                self._disabled, hit = None, True
            if hit:
                self._save_state(st)
            every = self._secrets()
            if every.pop(ext_id, None):
                self._save_secrets(every)
            if ext_id in self.bundled:
                self.catalog[ext_id] = self.bundled[ext_id]

    def remove(self, ext_id: str) -> None:
        if ext_id in RESERVED:
            return
        if self.custom(ext_id):
            # Someone else's version: gone, Pushraker's own back
            self._stop(ext_id)
            try:
                shutil.rmtree((self._third_dir(ext_id) or "") + ".old",
                              ignore_errors=True)
                shutil.rmtree(self._third_dir(ext_id) or "")
            finally:
                self.forget(ext_id)
            if not self.installed(ext_id):
                # (ours was never here: nothing is left to have the
                # settings and the token it was given)
                self._forget_versions(ext_id)
            return
        if (self.catalog.get(ext_id) or {}).get("kind") == "plugin":
            self._set_declined(ext_id, True)
        self._stop(ext_id)
        self._forget_versions(ext_id)
        try:
            for d in self.former.pop(ext_id, ()):
                shutil.rmtree(d, ignore_errors=True)
            for d in (self._official_dir(ext_id), self._third_dir(ext_id)):
                if d and ext_id and ID_RE.match(ext_id):
                    shutil.rmtree(d + ".old", ignore_errors=True)
                    if os.path.isdir(d):
                        shutil.rmtree(d)
        finally:
            self.forget(ext_id)

    # -- loading --

    def forget(self, ext_id: str) -> None:
        self._modules.pop(ext_id, None)
        self._failed.pop(ext_id, None)
        i18n.release(ext_id)
        # (its own modules with it: a plugin of several files otherwise
        # ran its new __init__ with the old ones until a restart)
        name = _module_name(ext_id)
        for k in [k for k in list(sys.modules)
                  if k == name or k.startswith(name + ".")]:
            sys.modules.pop(k, None)

    def module(self, ext_id: str) -> Optional[ModuleType]:
        """An installed extension's module (imported once), or None (one
        that is turned off isn't loaded either)."""
        if self.disabled(ext_id):
            return None
        if ext_id in self._modules:
            return self._modules[ext_id]
        if ext_id in self._failed:
            return None
        folder = self.location(ext_id)
        if not folder:
            return None
        name = _module_name(ext_id)
        try:
            spec = importlib.util.spec_from_file_location(
                name, os.path.join(folder, "__init__.py"),
                submodule_search_locations=[folder])
            if spec is None or spec.loader is None:
                raise ImportError("no module")
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            # (its own texts in other languages: its locales folder)
            i18n.register(ext_id, folder)
            spec.loader.exec_module(mod)
        except (Exception, SystemExit) as e:    # (one that calls exit())
            sys.modules.pop(name, None)
            i18n.release(ext_id)
            self._failed[ext_id] = f"{type(e).__name__}: {e}"
            log.exception("[pushraker] loading %s", ext_id)
            return None
        self._modules[ext_id] = mod
        return mod

    def harness_class(self, ext_id: str) -> Optional[type]:
        """One installed harness's printer class (chosen by hand)."""
        man = self.manifest(ext_id) or {}
        if man.get("kind") != "harness":
            return None
        mod = self.module(ext_id)
        cls = getattr(mod, "PRINTER", None) if mod else None
        if isinstance(cls, type):
            cls.key = ext_id
            return cls
        return None

    def matching_harness(self, objects: Sequence[str],
                         on_printer: bool = True) -> Optional[str]:
        """The id of the harness whose manifest matches this object list
        (installed or not; third-party first), or None."""
        third = self.third_party()
        for ext_id, man in list(third.items()) + list(self.catalog.items()):
            if man.get("kind") == "harness" and \
                    matches(man, objects, on_printer):
                return ext_id
        return None

    def harness_classes(self, objects: Optional[Sequence[str]] = None,
                        on_printer: bool = True) -> List[type]:
        """The printers the installed harnesses know: third-party first (put
        there by hand, for this printer), then the official ones. With
        `objects`, only those whose manifest matches this printer are
        loaded (a third-party one's code runs only where it's meant to)."""
        third = self.third_party()
        ids = list(third) + [
            i for i, e in self.catalog.items() if e.get("kind") == "harness"]
        out = []
        for ext_id in ids:
            man = self.catalog.get(ext_id) or third.get(ext_id)
            if (man or {}).get("kind") != "harness":
                continue
            if objects is not None and not matches(man, objects, on_printer):
                continue
            mod = self.module(ext_id)
            cls = getattr(mod, "PRINTER", None) if mod else None
            if isinstance(cls, type):
                cls.key = ext_id
                out.append(cls)
        return out

    def custom(self, ext_id: str) -> bool:
        """A third-party copy that replaces the official one of this id
        (the user was warned)."""
        d = self._third_dir(ext_id)
        return bool(ext_id in self.catalog
                    and self.updatable(self.catalog[ext_id])
                    and d and os.path.isfile(os.path.join(d, "__init__.py")))

    def manifest(self, ext_id: str) -> Optional[Dict[str, Any]]:
        if self.custom(ext_id):
            return self.third_party().get(ext_id) or self.catalog[ext_id]
        return self.catalog.get(ext_id) or self.third_party().get(ext_id)

    def text(self, ext_id: str, man: Dict[str, Any], field: str,
             english: Any) -> str:
        """A manifest's text (its description, say) in Pushraker's
        language, else the manifest's English. An official one's
        translations are in the catalogue (tools/catalog.py): it is
        listed before it's downloaded. A third-party one's are in its own
        locales folder. Its key: <id>.manifest.<field>."""
        english, lang = str(english or ""), i18n.saying()
        if not english or lang == i18n.ENGLISH:
            return english
        key = f"{ext_id}.manifest.{field}"
        if man.get("third_party"):
            i18n.register(ext_id, self._third_dir(ext_id) or "")
            return i18n.extension(ext_id)(key, english)
        got: Any = man.get("translations")
        for k in (lang, key):
            got = got.get(k) if isinstance(got, dict) else None
        return got if isinstance(got, str) and got else english

    def events(self) -> List[str]:
        """Moonraker events the harnesses report faults on, from the
        manifests (listened for before any harness is loaded)."""
        out: List[str] = []
        for e in list(self.catalog.values()) + list(
                self.third_party().values()):
            out.extend(str(x) for x in e.get("events") or [])
        return list(dict.fromkeys(out))

    def harnesses_other(self) -> List[Dict[str, Any]]:
        """Pushraker › Plugins and harnesses, under the harness list: the
        official harnesses not here, and what each connector covers with
        no harness of its own (its "covers": Stock Klipper, other Bambu
        Lab printers): the printers supported out of the box. Shown only,
        not installed from there."""
        out = []
        for ext_id, man in self.catalog.items():
            cov = man.get("covers") if man.get("kind") == "harness" \
                and man.get("connector") == ext_id else None
            if isinstance(cov, dict) and cov.get("name"):
                out.append({"id": ext_id, "name": self.text(
                                ext_id, man, "covers.name", cov["name"]),
                            "connector": CONNECTOR_LABELS.get(ext_id, ""),
                            "models": [self.text(
                                ext_id, man, f"covers.models.{n}", m)
                                for n, m in enumerate(
                                    cov.get("models") or [], 1)],
                            "experimental": list(cov.get("experimental")
                                                 or [])})
            if not self.updatable(man) or man.get("kind") != "harness" \
                    or self.installed(ext_id):
                continue
            exp = list(man.get("experimental") or [])
            out.append({"id": ext_id, "name": str(man.get("name") or ext_id),
                        "connector": CONNECTOR_LABELS.get(
                            str(man.get("connector") or ""), ""),
                        "models": [m for m in man.get("models") or []
                                   if m not in exp],
                        "experimental": exp})
        return sorted(out, key=lambda x: x["name"].lower())

    def overview(self, objects: Sequence[str],
                 on_printer: bool = True) -> List[Dict[str, Any]]:
        """For the Plugins tab: every official and installed third-party
        extension, and where it stands on this printer."""
        rows = []
        for ext_id, man in list(self.catalog.items()) + [
                x for x in self.third_party().items()
                if x[0] not in self.catalog]:
            rows.append({
                "id": ext_id, "kind": man.get("kind"),
                "name": man.get("name") or ext_id,
                # A plugin: "hardware" (MMUs, dryers) or "software"
                "type": str(man.get("type") or ""),
                "version": str(man.get("version") or ""),
                # Someone else's version in place of ours (and our name);
                # another version of ours the user chose and holds
                "custom": self.custom(ext_id),
                "replaces": str(self.catalog[ext_id].get("name") or ext_id)
                if self.custom(ext_id) else "",
                "held": bool(man.get("held")),
                "description": self.text(ext_id, man, "description",
                                         man.get("description")),
                # (a web address only: the page makes a link of it)
                "url": str(man.get("url") or "") if re.match(
                    r"https?://", str(man.get("url") or ""), re.I) else "",
                "rows": list(man.get("rows") or []),
                "third_party": bool(man.get("third_party")),
                # Not yet proven on enough printers: marked [experimental]
                "experimental": man.get("experimental") is True,
                "source": (man.get("source") or {}).get("url"),
                "installed": self.installed(ext_id),
                "loaded": ext_id in self._modules,
                "needed": matches(man, objects, on_printer),
                # Says which hardware it's for (its manifest's "match"):
                # the page says "Not detected" where no printer has that
                "matchable": bool(man.get("match")),
                # What's left to do once it's installed (shown next to
                # "Installed")
                "note": self.text(ext_id, man, "installed_note",
                                  man.get("installed_note")),
                "docs": _docs_url(man, bool(man.get("third_party")),
                                  self.ref),
                "error": self._failed.get(ext_id),
                "size": man.get("size"),
                # "2.0 MB": next to the version offered (its build for
                # this computer included)
                "size_text": size_text(ext_id),
                "global": bool(man.get("global")),
                # Enable plugin: None, it has no such switch
                "enabled": not self.disabled(ext_id)
                if self.can_disable(ext_id) else None,
                # Its own settings (its Settings): each declared one, with
                # its value now
                # (a secret one: only whether it's stored)
                "options": [dict(o, value=self.options(ext_id).get(
                    str(o.get("id"))), **({"has": bool(self.secret(
                        ext_id, str(o.get("id"))))}
                        if o.get("type") == "secret" else {}), **{
                        k: self.text(ext_id, man,
                                     f"options.{o.get('id')}.{k}", o[k])
                        for k in ("label", "info") if o.get(k)})
                    for o in man.get("options") or []],
                # A plugin built for each kind of computer: this one's
                "build": build_name(build_key())
                if man.get("builds") is not None else "",
                "printer_changes": list(man.get("printer_changes") or []),
            })
        return rows


def _module_name(ext_id: str) -> str:
    return f"pushraker_ext_{ext_id}"


def _docs_url(man: Dict[str, Any], third_party: bool,
              ref: Optional[str] = None) -> str:
    """An extension's guide: an official one's "docs" is a page of ours
    and its anchor; a third-party one's must be a full https address."""
    d = str(man.get("docs") or "")
    if not d:
        return ""
    if d.startswith("https://"):
        return d
    return "" if third_party or "/" in d or ".." in d \
        else docs_address("docs/" + d, ref)


def _read_manifest(folder: str) -> Optional[Dict[str, Any]]:
    for kind, fname in MANIFESTS.items():
        p = os.path.join(folder, fname)
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as f:
                    man = json.load(f)
            except (OSError, ValueError):
                return None
            if not isinstance(man, dict) or \
                    not ID_RE.match(str(man.get("id"))):
                return None
            man["kind"] = kind
            return _shaped(man)
    return None


def _shaped(man: Dict[str, Any]) -> Dict[str, Any]:
    """A manifest with each field the kind of thing it's read as: someone
    else's plugin with a list where a table belongs made the Plugins page
    fail to load, with no way left to remove the plugin."""
    for key in ("match", "builds", "files"):
        if key in man and not isinstance(man[key], dict):
            man.pop(key)
    if "match" in man:
        man["match"] = {
            k: [x for x in v if isinstance(x, str)]
            if isinstance(v, list) else v
            for k, v in man["match"].items()
            if isinstance(v, bool if k == "any" else list)}
    for key in ("rows", "models", "experimental", "printer_changes",
                "hardware", "events"):
        # (experimental: a plugin's is yes or no, a harness's the models)
        if key in man and not (key == "experimental"
                               and isinstance(man[key], bool)):
            man[key] = [str(x) for x in man[key]] \
                if isinstance(man[key], (list, tuple)) else []
    if "standalone_requires" in man:
        man["standalone_requires"] = [
            r for r in man["standalone_requires"]
            if isinstance(r, dict)] \
            if isinstance(man["standalone_requires"], list) else []
    if "options" in man:
        man["options"] = [o for o in man["options"]
                          if isinstance(o, dict) and o.get("id")] \
            if isinstance(man["options"], list) else []
    for key in ("name", "description", "version", "url", "docs", "type",
                "maker", "connector", "requires", "release"):
        if key in man and not isinstance(man[key], str):
            man[key] = str(man[key]) if isinstance(
                man[key], (int, float)) else ""
    return man


def _find_manifests(root: str) -> List[Tuple[str, Dict[str, Any]]]:
    out = []
    man = _read_manifest(root)
    if man and os.path.isfile(os.path.join(root, "__init__.py")):
        out.append((root, man))
    for sub in ("harnesses", "plugins", ""):
        base = os.path.join(root, sub) if sub else root
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            d = os.path.join(base, name)
            if not os.path.isdir(d) or d == root:
                continue
            man = _read_manifest(d)
            if man and os.path.isfile(os.path.join(d, "__init__.py")) and \
                    all(m["id"] != man["id"] for _, m in out):
                out.append((d, man))
    return out


def _safe_extract(blob: bytes, dest: str) -> None:
    """A repository's tarball, files and folders only, nothing outside
    `dest` (no links, no absolute or ../ paths)."""
    total = count = 0
    import tarfile      # (its first use: a printer is short on memory)
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        # One at a time: the whole list first would be read (and held)
        # before any limit was checked
        for member in tar:
            name = member.name
            count += 1
            if count > MAX_ENTRIES:
                raise RuntimeError(i18n.t("srv.ext.repo.files"))
            total += max(0, member.size)
            if total > MAX_UNPACKED:
                raise RuntimeError(i18n.t("srv.ext.repo.unpacked"))
            if name.startswith("/") or ".." in name.split("/"):
                raise RuntimeError(i18n.t("srv.ext.repo.path", file=name))
            if member.isdir():
                os.makedirs(os.path.join(dest, name), exist_ok=True)
            elif member.isfile():
                path = os.path.join(dest, name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                src = tar.extractfile(member)
                if src is None:
                    continue
                with open(path, "wb") as f:
                    shutil.copyfileobj(src, f)
            # links and devices are skipped


def _safe_unzip(blob: bytes, dest: str) -> None:
    """An uploaded .zip, as _safe_extract: files and folders only,
    nothing outside `dest`, at most MAX_UNPACKED."""
    total = 0
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        if len(z.infolist()) > MAX_ENTRIES:
            raise RuntimeError(i18n.t("srv.ext.zip.files"))
        for info in z.infolist():
            name = info.filename
            total += max(0, info.file_size)
            if total > MAX_UNPACKED:
                raise RuntimeError(i18n.t("srv.ext.zip.unpacked"))
            if name.startswith("/") or "\\" in name \
                    or ".." in name.split("/"):
                raise RuntimeError(i18n.t("srv.ext.zip.path", file=name))
            # A link (its mode says so) is skipped
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                continue
            path = os.path.join(dest, name)
            if info.is_dir():
                os.makedirs(path, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with z.open(info) as src, open(path, "wb") as f:
                shutil.copyfileobj(src, f)


# The process's registry (component.py points it at its data folder)
REGISTRY = Registry()


def model_by_config(man: Dict[str, Any], settings: Any) -> str:
    """The model a harness's manifest reads from Klipper's settings
    (configfile.settings): "model_by": {"config": [section, option],
    "ranges": [[up to, model], ...]}, the first range the value is at most
    (the Neptune 4 Pro, Plus and Max by bed size). "" when it can't tell."""
    rule = (man or {}).get("model_by") or {}
    try:
        section, option = rule["config"]
        value = float((settings or {})[section][option])
        for top, model in rule["ranges"]:
            if value <= float(top):
                return str(model)
    except (KeyError, TypeError, ValueError):
        pass
    return ""


def module(ext_id: str) -> Optional[ModuleType]:
    return REGISTRY.module(ext_id)


# Plugins the user turned off for the printer being worked out (standalone:
# Pushraker › Plugins and harnesses › Settings). Set only around that work (excluding()),
# which never awaits, so another printer's never mixes in.
_OFF: frozenset = frozenset()


@contextlib.contextmanager
def excluding(ids: Iterable[str]) -> Iterator[None]:
    """active() says None for these plugins while this lasts."""
    global _OFF
    before, _OFF = _OFF, frozenset(ids)
    try:
        yield
    finally:
        _OFF = before


def active(ext_id: str, objects: Sequence[str],
           on_printer: bool = True) -> Optional[ModuleType]:
    """An extension's module when this printer matches it and it's
    installed, else None (also when the user turned it off here)."""
    if ext_id in _OFF:
        return None
    man = REGISTRY.manifest(ext_id)
    if not man or not matches(man, objects, on_printer):
        return None
    return REGISTRY.module(ext_id)


# The console's words for downloads and the harness a printer uses
# (standalone's Add a printer, and a printer install's Printer screen)
def download_size(ext_id: str) -> str:
    """" (62 KB)": an official harness's or plugin's download size, for
    the console; "" when not known."""
    text = size_text(ext_id)
    return f" ({text})" if text else ""


def size_text(ext_id: str) -> str:
    """"62 KB", "2.0 MB": an official harness's or plugin's download size
    on this computer (its build for this computer included); "" when not
    known."""
    entry = REGISTRY.catalog.get(ext_id) or {}
    # (with its program's download for this computer, if it has one)
    size = int(entry.get("size") or 0) + int(
        ((entry.get("builds") or {}).get(build_key()) or {}).get("size")
        or 0)
    if not size:
        return ""
    return f"{size / 1024:.0f} KB" if size < 1024 * 1024 else \
        f"{size / 1024 / 1024:.1f} MB"


def is_connector(ext_id: str) -> bool:
    man = REGISTRY.manifest(ext_id) or {}
    return bool(man.get("connector")) and man.get("connector") == ext_id


def harness_line(harness: str, connector: str) -> str:
    """The console's line for the harness a printer is added with: its
    name and version, or the generic connector."""
    reg = REGISTRY
    entry = reg.catalog.get(harness) or reg.third_party().get(harness) \
        if harness and not is_connector(harness) else None
    if entry:
        v = entry.get("version")
        return i18n.t("srv.ext.harness", name=entry.get('name') or harness) + \
            (f" {v}" if v else "")
    return (i18n.t("srv.ext.harness_bambu")
            if connector == "bambu" else
            i18n.t("srv.ext.harness_elegoo")
            if connector == "elegoo" else
            i18n.t("srv.ext.harness_anycubic")
            if connector == "anycubic" else
            i18n.t("srv.ext.harness_marlin")
            if connector == "marlin" else
            i18n.t("srv.ext.harness_prusa")
            if connector == "prusa" else
            i18n.t("srv.ext.harness_moonraker"))
