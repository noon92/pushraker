#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""pushraker.extensions: harnesses and plugins outside the package. What
a printer needs, downloading the official ones (checksums, the release tag
then main), third-party ones from a GitHub repository, loading, and that
the package itself carries none of them.

  python3 tests/test_extensions.py
"""

import asyncio
import hashlib
import io
import zipfile
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
from pushraker import extensions as ex  # noqa: E402
from pushraker import printers  # noqa: E402

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _raises(f):
    try:
        f()
    except Exception:
        return True
    return False


def repo_files(folder, ext_id):
    d = os.path.join(ROOT, folder, ext_id)
    out = {}
    for name in ex.load_catalog()[ext_id]["files"]:
        with open(os.path.join(d, name), "rb") as f:
            out[name] = f.read()
    return out


class GitHub:
    """raw.githubusercontent.com: `served` maps (ref, folder, id, file) to
    bytes; anything else 404s."""

    def __init__(self, served):
        self.served = served
        self.asked = []

    def __call__(self, url, timeout=None):
        self.asked.append(url)
        parts = url.split("/noon92/pushraker/", 1)[1].split("/")
        # (a file in a folder of its own: locales/tlh.po)
        key = tuple(parts[:3] + ["/".join(parts[3:])]) \
            if len(parts) > 3 and parts[1] in ("harnesses", "plugins") \
            else tuple(parts)
        if key in self.served:
            return Resp(self.served[key])
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)


def tarball(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.SYMTYPE
                info.linkname = "/etc/passwd"
                tar.addfile(info)
                continue
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def run_tests():
    print("Harnesses and plugins (pushraker.extensions)")
    cat = ex.load_catalog()
    check("the catalogue lists the official ones",
          {"snapmaker_u1", "creality", "afc", "flashforge", "ace",
           "happy_hare", "qidi"}
          <= set(cat), sorted(cat))
    check("each with every file's checksum",
          all(e["files"] and all(len(h) == 64 for h in e["files"].values())
              for e in cat.values()))
    r = subprocess.run([sys.executable,
                        os.path.join(ROOT, "tools", "catalog.py"), "--check"],
                       capture_output=True, text=True)
    check("extensions.json matches harnesses/ and plugins/ "
          "(tools/catalog.py --check)", r.returncode == 0,
          r.stdout + r.stderr)
    # The version history: each version's commit really holds its files
    # (Install another version downloads from it). Needs the whole git
    # history: skipped in a shallow or absent clone
    shallow = subprocess.run(["git", "rev-parse", "--is-shallow-repository"],
                             cwd=ROOT, capture_output=True, text=True)
    if shallow.returncode == 0 and shallow.stdout.strip() == "false":
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import catalog
        with open(os.path.join(ROOT, "extensions-history.json")) as f:
            versions = json.load(f)["versions"]
        wrong = [f"{v['id']} {v['version']}" for v in versions
                 if v.get("commit") and not catalog.files_at(v, v["commit"])]
        check("version history: every version's commit holds its files",
              not wrong, wrong)
    else:
        print("  skip  version history's commits (no full git history)")

    check("download places: a test build's branch, the release tag, main",
          ex.refs("1.2.3+t1", "architecture")
          == ["architecture", "v1.2.3", "main"]
          and ex.refs("1.2.3") == ["v1.2.3", "main"])
    reg = ex.Registry(dev=False)
    u1 = ["print_stats", "print_task_config", "extruder"]
    hi = ["print_stats", "box", "extruder"]
    voron = ["print_stats", "AFC", "AFC_lane lane1", "save_variables"]
    check("a U1 needs the U1 harness only", reg.wanted(u1) == ["snapmaker_u1"],
          reg.wanted(u1))
    check("a Hi needs the Creality harness", reg.wanted(hi) == ["creality"],
          reg.wanted(hi))
    check("a Voron with AFC and save_variables: AFC, no harness",
          reg.wanted(voron) == ["afc"], reg.wanted(voron))
    q2 = ["print_stats", "extruder", "multi_color_controller",
          "load_cell_probe", "mmu", "mmu_machine"]
    check("a Qidi Q2 needs the Qidi harness and the Happy Hare plugin",
          reg.wanted(q2) == ["qidi", "happy_hare"],
          reg.wanted(q2))
    # DIEHARDave's printers (their object lists, Dec 2026)
    def fx(name):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "fixtures", f"objects-{name}.json")) as f:
            return json.load(f)
    for fixture, want in (
            ("flashforge-ad5x-zmod", ["flashforge", "afc"]),
            ("flashforge-ad5x-kiln", ["flashforge", "afc", "ff_vds"]),
            ("flashforge-creator5-zmod", ["flashforge", "afc"]),
            ("flsun-t1-pro", ["flsun_t1"]),
            ("elegoo-neptune4pro-opennept4une", ["elegoo_neptune4"]),
            # Mud's Q2 (mainline Klipper, Happy Hare on the Qidi Box)
            ("qidi-q2-happy-hare", ["qidi", "happy_hare"])):
        got = reg.wanted(fx(fixture))
        check(f"{fixture}: its harness first, then its plugins",
              got[0] == want[0] and set(got) == set(want), got)
    # DeltaKit v0.5.0 (issue 26): the T1's objects renamed deltakit_*;
    # deltakit_power_loss is on every DeltaKit printer, so not the T1's
    renamed = [{"t1_box_light": "deltakit_box_light",
                "t1_power_loss": "deltakit_power_loss"}.get(o, o)
               for o in fx("flsun-t1-pro")]
    got = reg.wanted(renamed)
    check("FLSUN T1 on DeltaKit v0.5.0: its harness",
          got and got[0] == "flsun_t1", got)
    other = [o for o in renamed if o != "deltakit_box_light"]
    check("...a printer with deltakit_power_loss alone: not the T1",
          "flsun_t1" not in reg.wanted(other), reg.wanted(other))
    from pushraker.standalone import scan as sc
    got = sc.bambu_identify("0309DA542703256")
    check("a Bambu A1 mini found by its serial: the A1 harness",
          got["harness"] == "bambu_a1"
          and got["model"] == "Bambu Lab A1 mini", got)
    n4 = reg.manifest("elegoo_neptune4")
    check("Neptune 4: the model by bed size",
          [ex.model_by_config(n4, {"stepper_y": {"position_max": v}})
           for v in (235, 330, 430)] == [
              "Elegoo Neptune 4 Pro", "Elegoo Neptune 4 Plus",
              "Elegoo Neptune 4 Max"]
          and ex.model_by_config(n4, {}) == "")
    # Guide links: a test build from a branch links that branch's docs
    link = ex.DOCS_MAIN + "docs/install-standalone.md#adding-your-printers"
    real = ex.catalog_ref
    try:
        ex.catalog_ref = lambda path=None: "architecture"
        check("guide links: a branch build links its branch's docs",
              ex.docs_links(link) == "https://github.com/noon92/pushraker/"
              "blob/architecture/docs/install-standalone.md"
              "#adding-your-printers")
        ex.catalog_ref = lambda path=None: ""
        check("...a release links main's", ex.docs_links(link) == link)
    finally:
        ex.catalog_ref = real
    # Installed extensions are readable by everyone (Klipper reads the
    # connector's macro file as another user than the installer)
    import stat, tempfile as _tf
    with _tf.TemporaryDirectory() as d:
        r2 = ex.Registry(d, dev=False)
        r2._write(os.path.join(d, "moonraker"), {"pushraker.cfg": b"x",
                                                  "sub/a.py": b"y"})
        mode = stat.S_IMODE(os.stat(os.path.join(d, "moonraker")).st_mode)
        check("an installed extension's folder is readable by everyone "
              "(0755, not mkdtemp's 0700)", mode & 0o055 == 0o055, oct(mode))
    check("a plain printer needs nothing",
          reg.wanted(["print_stats", "extruder"]) == [])
    check("paths_any only counts on the printer itself",
          not ex.matches({"match": {"paths_any": ["/"]}}, [], False)
          and ex.matches({"match": {"paths_any": ["/"]}}, [], True))
    check("no match rules: installed by hand only",
          not ex.matches({"match": {}}, ["x"]))

    with tempfile.TemporaryDirectory() as tmp:
        files = repo_files("harnesses", "snapmaker_u1")
        tag = "v" + ex.__version__.split("+")[0]
        gh = GitHub({(tag, "harnesses", "snapmaker_u1", n): d
                     for n, d in files.items()})
        reg = ex.Registry(os.path.join(tmp, "ext"), dev=False, opener=gh)
        reg.ref = ""   # as a release (a test build names its branch)
        check("not installed: nothing loads",
              reg.module("snapmaker_u1") is None
              and printers.Printer.__name__ == "Printer")
        reg.forget("snapmaker_u1")
        check("ensure(harnesses=False), the user's 'no harness' choice: "
              "no printer harness downloaded",
              reg.ensure(u1, harnesses=False) == [] and not gh.asked)
        check("...and 'moonraker' as the choice: a plain Klipper printer",
              type(printers.detect(u1, True, "moonraker")) is printers.Printer)
        lines = []
        done = reg.ensure(u1, log_lines=lines)
        check("ensure() downloads what the printer needs, from this "
              "version's tag", done == ["snapmaker_u1"]
              and all(f"/{tag}/harnesses/snapmaker_u1/" in u
                      for u in gh.asked), gh.asked)
        check("...the console stays short: no line per file or checksum",
              not any("Downloading http" in x or "Checksums" in x
                      for x in lines), lines)
        mod = reg.module("snapmaker_u1")
        check("then it loads, its printer class exported",
              mod is not None and mod.PRINTER.__name__ == "SnapmakerU1")
        classes = reg.harness_classes()
        check("harness_classes: the installed ones, keyed by id",
              [c.key for c in classes] == ["snapmaker_u1"])
        check("ensure() again: nothing to do", reg.ensure(u1) == [])
        # A file changed on disk (an older version's, or tampered with)
        path = os.path.join(tmp, "ext", "snapmaker_u1", "__init__.py")
        with open(path, "a") as f:
            f.write("\n# changed\n")
        reg.forget("snapmaker_u1")
        check("a file that doesn't match the checksum: not loaded",
              reg.module("snapmaker_u1") is None
              and reg.missing(u1) == ["snapmaker_u1"])
        reg.ensure(u1)
        check("...and reinstalled", reg.module("snapmaker_u1") is not None)

        # A test build: no tag yet, main has the right files
        files = repo_files("plugins", "afc")
        gh2 = GitHub({("main", "plugins", "afc", n): d
                      for n, d in files.items()})
        reg2 = ex.Registry(os.path.join(tmp, "ext2"), dev=False,
                           opener=gh2, version="9.9.9+test1")
        reg2.ref = ""   # as a release (a test build names its branch)
        lines = []
        reg2.install("afc", lines)
        check("no release tag: main, checksums still decide",
              reg2.installed("afc") and "/v9.9.9/" in gh2.asked[0]
              and any("/main/" in u for u in gh2.asked), (lines, gh2.asked))
        # Wrong bytes everywhere: refused, nothing written
        gh3 = GitHub({("main", "plugins", "ff_vds", n): b"evil"
                      for n in cat["ff_vds"]["files"]})
        reg3 = ex.Registry(os.path.join(tmp, "ext3"), dev=False, opener=gh3)
        try:
            reg3.install("ff_vds")
            ok = False
        except RuntimeError as e:
            ok = "checksum" in str(e)
        check("files that don't match: refused", ok
              and not os.path.exists(os.path.join(tmp, "ext3",
                                                  "ff_vds")))
        reg3.ensure(voron)
        check("ensure(): one that can't be had is skipped (the printer "
              "works without it)", not reg3.installed("ff_vds"))

        # Off the printer only: the Python packages a harness needs there
        ran = []
        reg10 = ex.Registry(os.path.join(tmp, "ext10"), dev=True)
        reg10.pip = lambda cmd: ran.append(cmd) or True
        reg10.catalog = dict(reg10.catalog)
        reg10.catalog["creality"] = dict(
            reg10.catalog["creality"], standalone_requires=[
                {"pip": "nonexistent-pkg>=1", "import": "nonexistent_mod"},
                {"pip": "json", "import": "json"}])
        check("on a printer: never", reg10.ensure_requirements(hi) == []
              and not ran)
        got = reg10.ensure_requirements(hi, on_printer=False)
        check("off the printer: what's missing, into the data folder",
              got == ["nonexistent-pkg>=1"] and len(ran) == 1
              and ran[0][-3:] == ["--target", reg10.pylib(),
                                  "nonexistent-pkg>=1"], ran)
        check("...only for the harnesses this printer uses",
              reg10.ensure_requirements(u1, on_printer=False) == [])
        check("the Creality harness asks for aiortc off the printer",
              {"pip": "aiortc>=1.6", "import": "aiortc"} in
              ex.load_catalog()["creality"]["standalone_requires"])
        reg10.pip = lambda cmd: False
        reg10.ensure_requirements(hi, on_printer=False)
        n = len(ran)
        reg10.ensure_requirements(hi, on_printer=False)
        check("a failed install isn't retried at every ready", len(ran) == n)

        # Offline: from a folder at hand, same checksums
        reg4 = ex.Registry(os.path.join(tmp, "ext4"), dev=False)
        reg4.install_files("creality", os.path.join(ROOT, "harnesses",
                                                    "creality"))
        check("install_files: from a folder (a firmware image built "
              "offline)", reg4.installed("creality"))
        # A firmware image's own copy (SYSTEM_DIRS), used with no network
        saved_dirs = ex.SYSTEM_DIRS
        try:
            ex.SYSTEM_DIRS = (os.path.join(tmp, "ext4"),)
            reg11 = ex.Registry(os.path.join(tmp, "empty"), dev=False)
            check("a firmware image's copy is used", reg11.installed(
                "creality") and reg11.missing(hi) == [])
            with open(os.path.join(tmp, "ext4", "creality", "__init__.py"),
                      "a") as f:
                f.write("# changed\n")
            check("...only when it matches this version's checksums",
                  not reg11.installed("creality"))
        finally:
            ex.SYSTEM_DIRS = saved_dirs

        # Third party
        good = tarball({
            "repo-main/README.md": b"hi",
            "repo-main/harnesses/my_printer/harness.json": json.dumps({
                "id": "my_printer", "name": "My printer",
                "match": {"objects_any": ["my_object"]}}).encode(),
            "repo-main/harnesses/my_printer/__init__.py": (
                b"from pushraker.printers import Printer\n"
                b"class Mine(Printer):\n"
                b"    name = 'Mine'\n"
                b"    @classmethod\n"
                b"    def matches(cls, o):\n"
                b"        return 'my_object' in o\n"
                b"PRINTER = Mine\n"),
        })
        gh5 = lambda url, timeout=None: Resp(good)  # noqa: E731
        reg5 = ex.Registry(os.path.join(tmp, "ext5"), dev=False, opener=gh5)
        got = reg5.install_repo("https://github.com/someone/repo")
        check("third party: from a GitHub repository",
              got == ["my_printer"] and reg5.installed("my_printer"))
        tp = reg5.third_party()
        check("...with where it came from",
              tp["my_printer"]["source"]["url"]
              == "https://github.com/someone/repo")
        classes = reg5.harness_classes()
        check("...its printer recognised", classes
              and classes[0].key == "my_printer"
              and classes[0].matches(["my_object"]))
        check("...but only loaded for a printer it matches",
              reg5.harness_classes(["print_stats"]) == []
              and len(reg5.harness_classes(["my_object"])) == 1)
        reg5.remove("my_printer")
        check("...and removed", not reg5.installed("my_printer"))

        # The same as a .zip the user uploads (Plugins > Upload .zip)
        import zipfile as _zf

        def zipped(files):
            buf = io.BytesIO()
            with _zf.ZipFile(buf, "w") as z:
                for name, data in files.items():
                    z.writestr(name, data)
            return buf.getvalue()
        mine = {"my_printer/harness.json": json.dumps({
            "id": "my_printer", "name": "My printer",
            "match": {"objects_any": ["my_object"]}}).encode(),
            "my_printer/__init__.py": b"PRINTER = None\n"}
        got = reg5.install_upload(zipped(mine), "my_printer.zip")
        check("upload: a harness from a .zip, marked third party, with the "
              "file it came from", got == ["my_printer"]
              and reg5.third_party()["my_printer"]["source"]["file"]
              == "my_printer.zip", reg5.third_party().get("my_printer"))
        reg5.remove("my_printer")
        conn = {"my_conn/harness.json": json.dumps({
            "id": "my_conn", "name": "My connector", "connector": "my_conn",
            "match": {}}).encode(), "my_conn/__init__.py": b""}
        for files, what, why in (
                (conn, "a connector", "connector"),
                ({"../evil/harness.json": b"{}"}, "a path outside the folder",
                 "Unsafe path"),
                ({"x/readme.txt": b"hi"}, "no harness.json or plugin.json",
                 "No harness.json")):
            try:
                reg5.install_upload(zipped(files), "x.zip")
                said = ""
            except RuntimeError as e:
                said = str(e)
            check(f"upload refused: {what}", why in said, said)
        try:
            reg5.install_upload(b"not a zip", "x.zip")
            said = ""
        except RuntimeError as e:
            said = str(e)
        check("upload refused: not a .zip", said == "Not a .zip file", said)

        many = {f"p/e{i}": b"" for i in range(ex.MAX_ENTRIES + 1)}
        many["p/plugin.json"] = b"{}"
        for blob, how in ((zipped(many), reg5.install_upload),
                          (tarball(many), None)):
            try:
                if how:
                    how(blob, "x.zip")
                else:
                    ex.Registry(os.path.join(tmp, "ext5b"), dev=False,
                                opener=lambda url, timeout=None: Resp(blob)
                                ).install_repo("https://github.com/a/b")
                said = ""
            except RuntimeError as e:
                said = str(e)
            check("refused: thousands of files (%s)"
                  % ("upload" if how else "repository"),
                  "too many files" in said, said)
        two = dict(mine)
        two.update({k.replace("my_conn", "z_conn"): v.replace(
            b"my_conn", b"z_conn") for k, v in conn.items()})
        try:
            reg5.install_upload(zipped(two), "x.zip")
        except RuntimeError:
            pass
        check("upload refused for one of two: neither installed",
              not reg5.installed("my_printer"), reg5.third_party())
        mac = dict(("top/" + k, v) for k, v in mine.items())
        mac["__MACOSX/top/._harness.json"] = b"x"
        got = reg5.install_upload(zipped(mac), "x.zip")
        check("upload: a .zip made on a Mac (its __MACOSX folder beside "
              "the user's)", got == ["my_printer"], got)
        reg5.remove("my_printer")

        # A third-party plugin, as docs/writing-plugins.md describes it
        plug = tarball({
            "my-dryer-main/plugin.json": json.dumps({
                "id": "my_dryer", "name": "My dryer",
                "description": "My dryer: drying done.",
                "match": {"objects_all": ["my_dryer"]},
                "docs": "plugins.md#nope"}).encode(),
            "my-dryer-main/__init__.py": (
                b"class Dryer:\n"
                b"    object = 'my_dryer'\n"
                b"    name = 'My dryer'\n"
                b"    fields = ['drying']\n"
                b"    def chambers(self, st):\n"
                b"        return {'': {'drying': bool(st.get('drying'))}}\n"
                b"    def connected(self, st):\n"
                b"        return True\n"
                b"    def error(self, st):\n"
                b"        return ''\n"
                b"def dryer_adapters(objects):\n"
                b"    return [Dryer()] if 'my_dryer' in objects else []\n"),
        })
        regp = ex.Registry(os.path.join(tmp, "extp"), dev=False,
                           opener=lambda url, timeout=None: Resp(plug))
        check("plugin repo: installed",
              regp.install_repo("https://github.com/someone/my-dryer")
              == ["my_dryer"] and "my_dryer" in regp.plugin_ids())
        saved_reg = ex.REGISTRY
        ex.REGISTRY = regp
        try:
            from pushraker import dryers
            found = dryers.find(["my_dryer", "print_stats"])
            check("...its dryer found when Klipper has its object",
                  len(found) == 1 and found[0].name == "My dryer")
            check("...and not without it",
                  dryers.find(["print_stats"]) == [])
        finally:
            ex.REGISTRY = saved_reg
        row = [r for r in regp.overview(["my_dryer"])
               if r["id"] == "my_dryer"][0]
        check("...listed as third party, detected, with no guide of ours",
              row["third_party"] and row["needed"] and row["docs"] == "")
        real, urls = regp.third_party, []
        for url in ("javascript:alert(1)", "https://x.org/p"):
            regp.third_party = lambda u=url: {
                k: dict(v, url=u) for k, v in real().items()}
            urls += [r["url"] for r in regp.overview(["my_dryer"])
                     if r["id"] == "my_dryer"]
        regp.third_party = real
        check("...its project's link: only a web address",
              urls == ["", "https://x.org/p"], urls)
        check("docs: an official plugin's guide is ours",
              ex._docs_url({"docs": "plugins.md#afc"}, False, "")
              == ex.DOCS_MAIN + "docs/plugins.md#afc")
        check("...a third party's only a full https address",
              ex._docs_url({"docs": "https://x.org/g"}, True)
              == "https://x.org/g"
              and ex._docs_url({"docs": "../x.md"}, False) == "")
        for name, blob, word in (
                ("a ../ path", tarball({"repo/../evil.py": b"x"}), "Unsafe"),
                ("an official id, not asked about yet",
                 tarball({"r/plugin.json": json.dumps(
                     {"id": "afc"}).encode(), "r/__init__.py": b""}),
                 "take its place"),
                ("nothing to install", tarball({"r/x": b""}), "No harness")):
            reg6 = ex.Registry(os.path.join(tmp, "ext6"), dev=False,
                               opener=lambda u, timeout=None, b=blob: Resp(b))
            try:
                reg6.install_repo("https://github.com/a/b")
                ok = False
            except RuntimeError as e:
                ok = word in str(e)
            check(f"third party refused: {name}", ok)
        for name, blob, word in (
                ("a reserved id", tarball({"r/plugin.json": json.dumps(
                    {"id": "third_party"}).encode(), "r/__init__.py": b""}),
                 "can't be"),
                ("over 20 MB unpacked", tarball({
                    "r/plugin.json": json.dumps({"id": "big"}).encode(),
                    "r/__init__.py": b"", "r/x": b"0" * (21 * 1024 * 1024)}),
                 "20 MB")):
            reg6 = ex.Registry(os.path.join(tmp, "ext8"), dev=False,
                               opener=lambda u, timeout=None, b=blob: Resp(b))
            try:
                reg6.install_repo("https://github.com/a/b")
                ok = False
            except RuntimeError as e:
                ok = word in str(e)
            check(f"third party refused: {name}", ok)
        # Several printers installing the same one at once (standalone)
        import threading
        gh9 = GitHub({(tag, "plugins", "afc", n): d
                      for n, d in repo_files("plugins", "afc").items()})
        reg9 = ex.Registry(os.path.join(tmp, "ext9"), dev=False, opener=gh9)
        errs = []

        def go():
            try:
                reg9.install("afc")
            except Exception as e:
                errs.append(e)
        threads = [threading.Thread(target=go) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        check("installs of the same one at once don't trip over each other",
              not errs and reg9.installed("afc"), errs)
        linked = tarball({"r/plugin.json": json.dumps(
            {"id": "linky"}).encode(), "r/__init__.py": b"",
            "r/passwd": None})
        reg7 = ex.Registry(os.path.join(tmp, "ext7"), dev=False,
                           opener=lambda u, timeout=None: Resp(linked))
        reg7.install_repo("https://github.com/a/b")
        check("third party: links are skipped", reg7.installed("linky")
              and not os.path.lexists(os.path.join(
                  tmp, "ext7", "third_party", "linky", "passwd")))
        try:
            reg7.install_repo("https://example.com/x")
            ok = False
        except RuntimeError as e:
            ok = "GitHub" in str(e)
        check("only GitHub repositories", ok)

        # detect(): with nothing installed, the generic printer
        saved = ex.REGISTRY
        try:
            ex.REGISTRY = ex.Registry(os.path.join(tmp, "none"), dev=False)
            p = printers.detect(u1)
            check("detect(): harness not installed: generic printer",
                  type(p) is printers.Printer and p.key == "generic")
            p = printers.Printer(voron)
            check("...and AFC not installed: no lanes", p.afc_lanes == []
                  and p.afc is None)
            ex.REGISTRY = reg
            p = printers.detect(u1)
            check("detect(): the installed harness",
                  type(p).__name__ == "SnapmakerU1"
                  and p.key == "snapmaker_u1")
        finally:
            ex.REGISTRY = saved

    # The package carries none of them
    with tempfile.TemporaryDirectory() as tmp:
        # Without build isolation where setuptools is at hand (offline);
        # with it otherwise (CI)
        for extra in (["--no-build-isolation"], []):
            r = subprocess.run([sys.executable, "-m", "pip", "wheel", "-q",
                                "--no-deps", *extra, "-w", tmp, ROOT],
                               capture_output=True, text=True)
            if r.returncode == 0:
                break
        names = []
        if r.returncode == 0:
            import zipfile
            whl = [f for f in os.listdir(tmp) if f.endswith(".whl")][0]
            names = zipfile.ZipFile(os.path.join(tmp, whl)).namelist()
        check("the wheel has the catalogue but no harness or plugin",
              "pushraker/extensions.json" in names and not any(
                  "harnesses/" in n or "plugins/" in n
                  or "snapmaker_u1" in n or "creality" in n.split("/")[-1]
                  for n in names), r.stderr[-400:] or names[:5])
        import argparse
        from pushraker import __main__ as cli
        check("install --harness writes it into [pushraker]",
              "harness: moonraker" in cli.section_text(argparse.Namespace(
                  name="X", error_index_url="", harness="moonraker")))
        check("the Moonraker connection is in the catalogue, not a printer",
              ex.load_catalog()["moonraker"].get("connector") == "moonraker"
              and not ex.load_catalog()["moonraker"].get("match"))
        check("...nor the Moonraker connection (a harness of its own)",
              not any(n.endswith(("standalone/client.py",
                                  "standalone/shim.py")) for n in names),
              [n for n in names if "standalone" in n])

    # A plugin the user removed isn't downloaded again by itself; the page
    # suggests it instead
    with tempfile.TemporaryDirectory() as tmp:
        files = repo_files("plugins", "afc")
        tag = "v" + ex.__version__.split("+")[0]
        gh = GitHub({(tag, "plugins", "afc", n): d for n, d in files.items()})
        reg = ex.Registry(os.path.join(tmp, "ext"), dev=False, opener=gh)
        reg.ref = ""
        voron = ["print_stats", "AFC", "AFC_lane lane1"]
        check("AFC on the printer: not downloaded unasked, suggested",
              reg.ensure(voron) == [] and not reg.installed("afc")
              and [x["id"] for x in reg.suggested(voron)] == ["afc"])
        reg.install("afc")
        check("installed when asked: nothing suggested",
              reg.installed("afc") and reg.suggested(voron) == [])
        reg.remove("afc")
        check("removed by the user: not downloaded again, suggested",
              reg.ensure(voron) == [] and not reg.installed("afc")
              and [x["id"] for x in reg.suggested(voron)] == ["afc"],
              reg.suggested(voron))
        reg.install("afc")
        check("installed again (asked for): no longer declined",
              reg.declined() == [] and reg.suggested(voron) == [])
        check("a plugin added by hand only (HelixScreen) is never suggested",
              not any(x["id"] == "helixscreen"
                      for x in reg.suggested(voron + ["helixscreen"])))
        # The "found, not installed" banner: closed once per install
        check("the banner: nothing closed at first",
              reg.banner(["happy_hare@U1", "afc@Hi"]) == [])
        check("...closed: kept",
              reg.banner(["happy_hare@U1", "afc@Hi"], close=True)
              == ["afc@Hi", "happy_hare@U1"]
              and reg.banner(["happy_hare@U1", "afc@Hi"]) == ["afc@Hi", "happy_hare@U1"])
        check("...a newly found one isn't closed",
              reg.banner(["happy_hare@U1", "afc@Hi", "ace@U1"])
              == ["afc@Hi", "happy_hare@U1"])
        check("...no longer found: forgotten, so it shows when it's back",
              reg.banner(["afc@Hi"]) == ["afc@Hi"]
              and reg.banner(["happy_hare@U1", "afc@Hi"]) == ["afc@Hi"])
    # Plugin updates without a new Pushraker: the newest catalogue read,
    # the update taken, kept across a restart, notified once
    import copy, hashlib, json as _json
    with tempfile.TemporaryDirectory() as tmp:
        files = repo_files("plugins", "afc")
        served = {("v0.5.0", "plugins", "afc", n): d
                  for n, d in files.items()}
        gh = GitHub(served)
        cat = ex.load_catalog()
        reg = ex.Registry(os.path.join(tmp, "ext"), dev=False, opener=gh,
                          catalog=copy.deepcopy(cat), version="0.5.0")
        reg.install("afc")
        was = cat["afc"]["version"]
        check("plugin updates: none before a check",
              reg.updates() == [] and reg.checked() == 0)
        new_files = dict(files)
        new_files["__init__.py"] = files["__init__.py"] + b"\n# newer\n"
        entry = copy.deepcopy(cat["afc"])
        entry["version"] = "9.0.0"
        entry["files"] = {n: hashlib.sha256(d).hexdigest()
                          for n, d in new_files.items()}
        newest = {"extensions": [entry, dict(copy.deepcopy(cat["ace"]),
                                             version="9.0.0")]}
        served[("main", "src", "pushraker", "extensions.json")] = \
            _json.dumps(newest).encode()
        for n, d in new_files.items():
            served[("main", "plugins", "afc", n)] = d
        ups = reg.check_updates()
        check("...Check for updates: the installed plugin's newer version, "
              "not one that isn't installed",
              [(u["id"], u["current"], u["latest"], u["ok"]) for u in ups]
              == [("afc", was, "9.0.0", True)] and reg.checked() > 0, ups)
        first = [u["id"] for u in reg.unnotified()]
        again = [u["id"] for u in reg.unnotified()]
        reg.mark_notified("afc", "9.0.0")
        check("...notified once, marked only once it went out",
              first == ["afc"] and again == ["afc"]
              and reg.unnotified() == [])
        reg.set_auto("afc", False)
        check("...its automatic check off: kept", not reg.auto("afc")
              and reg.auto("ace"))
        reg.update("afc")
        check("...Update: the newer files, checked, in place",
              reg.installed("afc") and reg.catalog["afc"]["version"]
              == "9.0.0" and reg.updates() == []
              and open(os.path.join(tmp, "ext", "afc", "__init__.py"), "rb")
              .read().endswith(b"# newer\n"))
        again = ex.Registry(None, dev=False, opener=gh,
                            catalog=copy.deepcopy(cat), version="0.5.0")
        again.configure(os.path.join(tmp, "ext"))
        check("...kept after a restart", again.installed("afc")
              and again.catalog["afc"]["version"] == "9.0.0")
        bundled_newer = copy.deepcopy(cat)
        bundled_newer["afc"]["version"] = "10.0.0"
        later = ex.Registry(None, dev=False, opener=gh,
                            catalog=bundled_newer, version="0.6.0")
        later.configure(os.path.join(tmp, "ext"))
        check("...a newer Pushraker's own copy wins",
              later.catalog["afc"]["version"] == "10.0.0")
        entry2 = dict(copy.deepcopy(entry), version="9.1.0",
                      requires_pushraker="99.0.0")
        served[("main", "src", "pushraker", "extensions.json")] = \
            _json.dumps({"extensions": [entry2]}).encode()
        ups = reg.check_updates()
        refused = False
        try:
            reg.update("afc")
        except RuntimeError as e:
            refused = "needs Pushraker 99.0.0" in str(e)
        check("...an update that needs a newer Pushraker: said, refused, "
              "the plugin as it was",
              [(u["latest"], u["ok"], u["requires"]) for u in ups]
              == [("9.1.0", False, "99.0.0")] and refused
              and reg.catalog["afc"]["version"] == "9.0.0"
              and reg.installed("afc"), ups)
        # Harnesses update the same way; connectors never
        check("...harnesses can be updated, connectors can't",
              reg.updatable(cat["creality"]) and reg.updatable(cat["afc"])
              and not reg.updatable(cat["moonraker"])
              and not reg.updatable(cat["bambu"]))
        served[("main", "plugins", "afc", "__init__.py")] = b"tampered"
        entry3 = dict(copy.deepcopy(entry), version="9.2.0")
        served[("main", "src", "pushraker", "extensions.json")] = \
            _json.dumps({"extensions": [entry3]}).encode()
        reg.check_updates()
        failed = False
        try:
            reg.update("afc")
        except RuntimeError:
            failed = True
        check("...files that don't match the list's checksums: refused, "
              "the plugin as it was", failed and reg.installed("afc")
              and reg.catalog["afc"]["version"] == "9.0.0")
    # Another version: from the history's commit, held there, released;
    # someone else's version in place of ours, with consent
    with tempfile.TemporaryDirectory() as tmp:
        files = repo_files("plugins", "afc")
        served = {("v0.5.0", "plugins", "afc", n): d
                  for n, d in files.items()}
        gh = GitHub(served)
        cat = ex.load_catalog()
        reg = ex.Registry(os.path.join(tmp, "ext"), dev=False, opener=gh,
                          catalog=copy.deepcopy(cat), version="0.5.0")
        reg.install("afc")
        old_files = dict(files)
        old_files["__init__.py"] = files["__init__.py"] + b"\n# old\n"
        old = dict(copy.deepcopy(cat["afc"]), version="0.9.0",
                   commit="abc123", made_for="0.4.8",
                   files={n: hashlib.sha256(d).hexdigest()
                          for n, d in old_files.items()})
        too_new = dict(copy.deepcopy(old), version="0.9.5",
                       requires_pushraker="9.0.0")
        conn = dict(copy.deepcopy(cat["moonraker"]), commit="abc123")
        served[("main", "extensions-history.json")] = _json.dumps(
            {"versions": [old, too_new, conn]}).encode()
        for n, d in old_files.items():
            served[("abc123", "plugins", "afc", n)] = d
        vs = reg.versions("afc")
        check("versions: every one in the history, newest first, the "
              "one needing a newer Pushraker marked",
              [(v["version"], v["ok"]) for v in vs]
              == [("0.9.5", False), ("0.9.0", True)], vs)
        check("...never a connector's", reg.versions("moonraker") == [])
        reg.install_version("afc", "0.9.0")
        check("...installed from its commit, checked, held",
              reg.catalog["afc"]["version"] == "0.9.0"
              and reg.catalog["afc"].get("held")
              and open(os.path.join(tmp, "ext", "afc", "__init__.py"),
                       "rb").read().endswith(b"# old\n"))
        st = reg._state()
        st["latest"] = {"afc": dict(copy.deepcopy(cat["afc"]),
                                    version="9.9.9")}
        reg._save_state(st)
        u = reg.updates()
        check("...held: the newer one shown, never notified",
              [(x["id"], x["held"]) for x in u] == [("afc", True)]
              and reg.unnotified() == [], u)
        st = reg._state()
        st["latest"] = {}
        reg._save_state(st)
        again = ex.Registry(None, dev=False, opener=gh,
                            catalog=copy.deepcopy(cat), version="0.6.0")
        again.configure(os.path.join(tmp, "ext"))
        check("...kept after a restart, even under a newer Pushraker",
              again.catalog["afc"]["version"] == "0.9.0"
              and again.installed("afc"))
        refused = False
        try:
            reg.install_version("afc", "0.9.5")
        except RuntimeError:
            refused = True
        check("...a version needing a newer Pushraker: refused",
              refused and reg.catalog["afc"]["version"] == "0.9.0")
        reg.release("afc")
        check("...Back to the newest: Pushraker's own again",
              reg.catalog["afc"]["version"] == cat["afc"]["version"]
              and not reg.catalog["afc"].get("held")
              and reg.installed("afc"))
        # Pushraker's own version found nowhere but at its commit (a test
        # build's): the version history says where
        own = {k: v for k, v in old.items() if k not in ("commit", "made_for")}
        reg2 = ex.Registry(os.path.join(tmp, "ext2"), dev=False, opener=gh,
                           catalog=dict(copy.deepcopy(cat), afc=own),
                           version="0.4.4.1")
        reg2.install("afc")
        check("a version no tag has: downloaded from its commit in the "
              "version history", reg2.installed("afc"))
        # Back to the newest after an update: the update, not Pushraker's
        # own older copy
        new_files = dict(files)
        new_files["__init__.py"] = files["__init__.py"] + b"\n# newest\n"
        newest = dict(copy.deepcopy(cat["afc"]), version="9.5.0",
                      files={n: hashlib.sha256(d).hexdigest()
                             for n, d in new_files.items()})
        for n, d in new_files.items():
            served[("main", "plugins", "afc", n)] = d
        st = reg._state()
        st["latest"] = {"afc": newest}
        reg._save_state(st)
        reg.update("afc")
        reg.install_version("afc", "0.9.0")
        reg.release("afc")
        check("...Back to the newest after an update: the update again",
              reg.catalog["afc"]["version"] == "9.5.0"
              and reg.installed("afc"), reg.catalog["afc"]["version"])
        # Someone else's AFC
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as z:
            z.writestr("afc/plugin.json", _json.dumps(
                {"id": "afc", "name": "AFC (fork)", "version": "7.0.0",
                 "match": {"objects_all": ["AFC"]}}))
            z.writestr("afc/__init__.py", "# fork\n")
        asked = None
        try:
            reg.install_upload(zbuf.getvalue(), "afc-fork.zip")
        except ex.Replaces as e:
            asked = e.name
        check("someone else's version of ours: asked first, nothing "
              "changed", asked and not reg.custom("afc")
              and reg.catalog["afc"]["version"] == "9.5.0", asked)
        reg.install_upload(zbuf.getvalue(), "afc-fork.zip", replace=True)
        check("...with consent: used in place of ours, never updated",
              reg.custom("afc") and reg.manifest("afc")["name"]
              == "AFC (fork)" and reg.location("afc").endswith(
                  os.path.join("third_party", "afc"))
              and not any(x["id"] == "afc" for x in reg.updates()))
        check("...listed once, marked Custom",
              [x["custom"] for x in reg.overview([])
               if x["id"] == "afc"] == [True])
        # Not a connector, ever
        zc = io.BytesIO()
        with zipfile.ZipFile(zc, "w") as z:
            z.writestr("moonraker/harness.json", _json.dumps(
                {"id": "moonraker", "kind": "harness", "name": "x"}))
            z.writestr("moonraker/__init__.py", "# not ours\n")
        no_conn = False
        try:
            reg.install_upload(zc.getvalue(), "m.zip", replace=True)
        except RuntimeError as e:
            no_conn = "connector" in str(e) and not isinstance(e,
                                                                ex.Replaces)
        check("...a connector's id: refused even when the user says yes",
              no_conn and not reg.custom("moonraker"))
        # A held version forgotten when removed
        reg.remove("afc")
        reg.install_version("afc", "0.9.0")
        reg.remove("afc")
        reg.install("afc")
        check("...a held version forgotten when removed",
              not reg.catalog["afc"].get("held")
              and "afc" not in (reg._state().get("held") or {}))
        check("...a file name outside its folder in a list: refused",
              _raises(lambda: reg._install("afc", []) if not reg.catalog
                      .update(afc=dict(reg.catalog["afc"], files={
                          "../evil.py": "0" * 64})) else None))
        reg.catalog["afc"] = dict(reg.bundled["afc"])
        reg.remove("afc")
        reg.install("afc")
        reg.install_upload(zbuf.getvalue(), "afc-fork.zip", replace=True)
        reg.remove("afc")
        check("...removed: ours back", not reg.custom("afc")
              and reg.installed("afc")
              and reg.manifest("afc")["name"] == cat["afc"]["name"])
    return _failures


def test_earlier_copy():
    """After an update, a harness's earlier copy is in use while this
    version's downloads (minutes, on a slow or dead network)."""
    print("an earlier version's copy, while the new one downloads")
    with tempfile.TemporaryDirectory() as d:
        reg = ex.Registry(d, dev=False)
        folder = os.path.join(d, "creality")
        os.makedirs(folder)
        with open(os.path.join(folder, "__init__.py"), "w") as f:
            f.write("PRINTER = None\n")
        check("an older version is there: used, and to be brought up",
              reg.installed("creality") and reg.stale("creality"))
        noted = os.path.join(folder, ex.AS_INSTALLED)
        with open(noted, "w") as f:
            json.dump({"__init__.py": hashlib.sha256(
                b"PRINTER = None\n").hexdigest()}, f)
        check("...as it was installed: used", reg.installed("creality"))
        with open(noted, "w") as f:
            json.dump({"__init__.py": "0" * 64}, f)
        check("...changed since it was installed: not",
              not reg.installed("creality"))
        os.remove(noted)
        seen = []

        def opener(url, timeout=0):
            seen.append(reg.location("creality"))
            raise OSError("no network")
        reg.opener = opener
        reg.ensure([], True, None, ["creality"])
        check("in use from before the download ends, and after it failed",
              seen and set(seen) == {folder}
              and reg.location("creality") == folder
              and reg.stale("creality"), seen)
        own = ex.OWN_DIR
        try:
            ex.OWN_DIR = os.path.join(d, "own")
            os.makedirs(os.path.join(ex.OWN_DIR, "moonraker"))
            with open(os.path.join(ex.OWN_DIR, "moonraker",
                                   "__init__.py"), "w") as f:
                f.write("")
            check("the package's own connector is used, whatever the "
                  "catalogue's checksums say", reg.location("moonraker")
                  == os.path.join(ex.OWN_DIR, "moonraker"))
        finally:
            ex.OWN_DIR = own


def test_plugin_options():
    """A plugin's own settings (its manifest's "options"): their
    defaults, one chosen, one it doesn't declare refused."""
    print("a plugin's own settings")
    cat = {"demo": {"kind": "plugin", "id": "demo", "name": "Demo",
                    "options": [{"id": "fast", "type": "bool",
                                 "default": False, "label": "Fast"}]}}
    with tempfile.TemporaryDirectory() as tmp:
        reg = ex.Registry(os.path.join(tmp, "ext"), dev=False, catalog=cat)
        check("off unless chosen", reg.options("demo") == {"fast": False})
        reg.set_option("demo", "fast", 1)
        check("...chosen: kept as yes or no",
              reg.options("demo") == {"fast": True})
        check("...one it doesn't declare refused",
              _raises(lambda: reg.set_option("demo", "nope", True)))
        reg._forget_versions("demo")
        check("...and gone with the plugin (uninstalled: its settings go)",
              reg.options("demo") == {"fast": False})


def test_build_keys():
    """Which build of a program (FFmpeg) this computer gets: by system,
    then processor; Linux by processor alone."""
    print("builds: which one for this computer")
    import platform
    real = (sys.platform, platform.machine)
    try:
        def key(plat, mach):
            sys.platform = plat
            platform.machine = lambda: mach
            return ex.build_key()
        check("Linux: by processor", key("linux", "aarch64") in
              ("aarch64", "armv7") and key("linux", "armv7l") == "armv7")
        check("a Mac: its own build, never Linux's",
              key("darwin", "arm64") == "darwin-arm64"
              and key("darwin", "x86_64") == "darwin-x86_64")
        check("Windows: its own build",
              key("win32", "AMD64") == "windows-x86_64")
        check("anything else: none (no Linux build on another system)",
              key("freebsd14", "amd64") == "")
        check("...named for people", ex.build_name("darwin-arm64")
              == "macOS (Apple silicon)")
    finally:
        sys.platform, platform.machine = real


def test_odd_manifests():
    """Someone else's manifest, every field of the wrong kind."""
    print("odd manifests")
    objs = ["mmu", "toolhead"]
    for match in ({"objects_any": 5}, {"objects_all": [["mmu"]]},
                  {"object_prefixes_any": {"a": 1}}, {"paths_any": [3.5]},
                  {"objects_any": "mmu"}, {"any": "yes",
                                           "objects_any": [None]}):
        man = ex._shaped({"id": "odd", "match": dict(match)})
        check(f"match {match}: not needed, never an error",
              ex.matches(man, objs) is False
              and ex.matches({"match": match}, objs) is False, man)
    man = ex._shaped({"id": "odd", "events": 3, "match": {
        "objects_any": ["mmu", 7], "any": True}, "standalone_requires": [
            "somepackage", {"pip": "x", "import": "json"}]})
    check("...what is right in it stays", ex.matches(man, objs)
          and man["events"] == [] and man["standalone_requires"]
          == [{"pip": "x", "import": "json"}], man)
    tmp = tempfile.mkdtemp()
    try:
        d = os.path.join(tmp, "third_party", "odd")
        os.makedirs(d)
        with open(os.path.join(d, "harness.json"), "w") as f:
            json.dump({"id": "odd", "name": "Odd", "events": [
                "acme:fault"], "standalone_requires": ["somepackage"]}, f)
        open(os.path.join(d, "__init__.py"), "w").close()
        reg = ex.Registry(tmp, dev=False, catalog={})
        real, ex.REGISTRY = ex.REGISTRY, reg
        try:
            got = printers.exception_events()
        finally:
            ex.REGISTRY = real
        check("a third-party harness's events are listened for",
              got == ("acme:fault",), got)
        check("...its packages given as plain text: passed over",
              reg.requirements_for("odd") == [])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    hh = ex.REGISTRY.module("happy_hare")
    check("Happy Hare's reason with a line of dots: still in plain words",
          hh.pause_text("gate empty\n...\nload it") == "Gate empty. Load it."
          and hh.pause_text(" . \n..") is None
          and hh.pause_text("To fix:\nrun MMU_UNLOCK")
          == "To fix: Run MMU_UNLOCK."
          and hh.console_error(
              "!! MMU issue: moved 3mm < 5mm, T0 -> T1")["message"]
          == "Moved 3mm < 5mm, T0 -> T1."
          and hh.console_error(
              "!! MMU issue: <b>Gate 1</b> empty")["key"] == "Gate 1 empty")


def test_harnesses_other():
    """Under the harness list: the official harnesses not here (what's
    supported out of the box) and stock Klipper; never a connector, never
    one that's installed."""
    print("other harnesses")
    cat = {"moonraker": {"kind": "harness", "id": "moonraker",
                         "connector": "moonraker", "name": "Moonraker",
                         "covers": {"name": "Stock Klipper", "models": [
                             "Any printer with Klipper and Moonraker"]}},
           "bambu": {"kind": "harness", "id": "bambu", "connector": "bambu",
                     "name": "Bambu Lab", "covers": {
                         "name": "Other Bambu Lab printers",
                         "experimental": ["Bambu Lab X2D"]}},
           "qidi": {"kind": "harness", "id": "qidi", "connector": "moonraker",
                    "name": "Qidi", "models": ["Plus4", "Q2"],
                    "experimental": ["Q2"]},
           "bambu_p1": {"kind": "harness", "id": "bambu_p1",
                        "connector": "bambu", "name": "Bambu Lab P1",
                        "models": ["P1S"]},
           "ffmpeg": {"kind": "plugin", "id": "ffmpeg", "name": "FFmpeg"}}
    with tempfile.TemporaryDirectory() as tmp:
        reg = ex.Registry(os.path.join(tmp, "ext"), dev=False, catalog=cat)
        got = reg.harnesses_other()
        check("the harnesses and what each connector covers (Stock "
              "Klipper, other Bambu Lab printers), by name; no connector, "
              "no plugin", [x["name"] for x in got]
              == ["Bambu Lab P1", "Other Bambu Lab printers", "Qidi",
                  "Stock Klipper"], got)
        check("...the connector's printers as it lists them",
              got[1]["experimental"] == ["Bambu Lab X2D"]
              and got[1]["connector"] == "Bambu", got[1])
        q = got[2]
        check("...each with its connector and printers, experimental apart",
              q["connector"] == "Klipper" and q["models"] == ["Plus4"]
              and q["experimental"] == ["Q2"], q)
        reg.installed = lambda i: i == "qidi"
        check("...not one that's installed",
              [x["id"] for x in reg.harnesses_other()]
              == ["bambu_p1", "bambu", "moonraker"])


def test_other_python():
    print("Packages that another Python installed (a system upgrade)")
    spec = [{"pip": "fakertc", "import": "fakertc_of_a_test"}]
    ours = "%d%d" % sys.version_info[:2]
    for name, usable in (("_core.cpython-306-x86_64-linux-gnu.so", False),
                         ("_core.cp306-win_amd64.pyd", False),
                         (f"_core.cpython-{ours}-darwin.so", True),
                         ("_core.abi3.so", True), ("core.py", True)):
        with tempfile.TemporaryDirectory() as tmp:
            lib = os.path.join(tmp, "_python")
            os.makedirs(os.path.join(lib, "fakertc_of_a_test"))
            for n in ("__init__.py", name):
                open(os.path.join(lib, "fakertc_of_a_test", n), "w").close()

            def registry():
                r = ex.Registry(tmp, dev=False, catalog={"creality": {
                    "id": "creality", "kind": "harness", "version": "1",
                    "files": {}, "standalone_requires": spec}})
                r.configure(tmp)
                return r

            def pip(cmd):
                ran.append(cmd[-2])
                os.makedirs(os.path.join(cmd[-2], "fakertc_of_a_test"))
                open(os.path.join(cmd[-2], "fakertc_of_a_test",
                                  "__init__.py"), "w").close()
                return True
            ran, path = [], list(sys.path)
            try:
                reg = registry()
                reg.pip = pip
                reg.requirements_for("creality")
                own = lib + "-%d.%d" % sys.version_info[:2]
                check(f"{name}: " + ("used as it is" if usable else
                                     "installed again, for this Python"),
                      ran == ([] if usable else [own])
                      and os.path.isdir(lib) == usable, ran)
                del ran[:]
                sys.path[:] = path
                sys.path_importer_cache.clear()
                reg = registry()
                reg.pip = pip
                check("...and there after a restart",
                      reg.requirements_for("creality") == [] and not ran
                      and reg.pylib() == (lib if usable else own), ran)
            finally:
                sys.path[:] = path
                sys.path_importer_cache.clear()


def test_replaced_never_installed():
    print("Someone else's version of a plugin that ours was never here for")
    with tempfile.TemporaryDirectory() as tmp:
        cat = {"obico": dict(ex.load_catalog()["obico"], options=[
            {"id": "address", "type": "address", "default": ""},
            {"id": "token", "type": "secret"}])}
        reg = ex.Registry(tmp, dev=False, catalog=cat)
        reg.configure(tmp)
        theirs = os.path.join(tmp, "third_party", "obico")
        os.makedirs(theirs)
        with open(os.path.join(theirs, "plugin.json"), "w") as f:
            json.dump({"id": "obico", "name": "Mine", "version": "1",
                       "options": cat["obico"]["options"]}, f)
        open(os.path.join(theirs, "__init__.py"), "w").close()
        reg.set_option("obico", "address", "http://192.0.2.1")
        reg.set_option("obico", "token", "not-a-real-token")
        was = (reg.custom("obico"), reg.secret("obico", "token"))
        reg.remove("obico")
        check("removed: its settings and its token go too",
              was == (True, "not-a-real-token")
              and not reg.installed("obico")
              and reg.secret("obico", "token") == ""
              and "obico" not in (reg._state().get("options") or {}),
              (was, reg._state()))


def test_builds():
    """A plugin with a program built for each kind of computer (FFmpeg):
    this computer's build downloaded from its release, checked,
    unpacked, made runnable; its size counted; offered only until it's
    installed (one for every printer)."""
    import gzip
    import hashlib
    print("builds for each kind of computer (FFmpeg)")
    d = os.path.join(ROOT, "plugins", "ffmpeg")
    files = {}
    for n in ("__init__.py", "plugin.json"):
        with open(os.path.join(d, n), "rb") as f:
            files[n] = f.read()
    program = b"#!/bin/sh\necho ffmpeg\n"
    gz = gzip.compress(program)
    key = ex.build_key()
    with open(os.path.join(d, "plugin.json")) as f:
        man = json.load(f)
    entry = dict(man, kind="plugin", size=sum(len(v) for v in files.values()),
                 files={n: hashlib.sha256(v).hexdigest()
                        for n, v in files.items()},
                 builds={key: {"file": f"ffmpeg-{key}.gz", "size": len(gz),
                               "sha256": hashlib.sha256(gz).hexdigest()}})
    tag = "v" + ex.__version__.split("+")[0]
    asked = []

    def opener(url, timeout=None):
        asked.append(url)
        if "/releases/download/" in url:
            if url.endswith(f"/{man['release']}/ffmpeg-{key}.gz"):
                return Resp(gz)
        else:
            name = url.rsplit("/", 1)[1]
            if f"/{tag}/plugins/ffmpeg/" in url and name in files:
                return Resp(files[name])
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    with tempfile.TemporaryDirectory() as tmp:
        reg = ex.Registry(os.path.join(tmp, "ext"), dev=False,
                          opener=opener, catalog={"ffmpeg": entry})
        reg.ref = ""
        check("offered for a printer with an RTSP-only camera",
              [x["id"] for x in reg.suggestions(["rtsp_camera"], False)]
              == ["ffmpeg"])
        lines = []
        reg.install("ffmpeg", lines)
        exe = os.path.join(reg.location("ffmpeg"), "bin", "ffmpeg")
        check("this computer's build: downloaded from its release, "
              "unpacked, runnable",
              os.path.isfile(exe) and os.access(exe, os.X_OK)
              and open(exe, "rb").read() == program, asked)
        check("...and said which", any(ex.build_name(key) in x
                                        for x in lines), lines)
        check("installed (one for every printer): not offered again",
              reg.suggestions(["rtsp_camera"], False) == [])
        # Pushraker updated, with a newer version of it: brought up to that
        # one too, though nothing Klipper has asks for it
        check("up to date: nothing to get", reg.missing([], False) == [])
        reg.catalog = {"ffmpeg": dict(entry, files=dict(
            entry["files"], **{"__init__.py": "0" * 64}))}
        check("a newer version came with Pushraker: to get",
              reg.missing([], False) == ["ffmpeg"])
        reg.ensure([], False)
        check("...the copy that's here used while that fails",
              reg.location("ffmpeg") and reg.installed("ffmpeg")
              and reg.missing([], False) == ["ffmpeg"])
        reg.catalog = {"ffmpeg": entry}
        reg._stale.clear()
        reg.forget("ffmpeg")
        row = [x for x in reg.overview([], False) if x["id"] == "ffmpeg"]
        check("its build named by its version (\"Installed 1.0.0 64-bit "
              "ARM\")", row and row[0]["build"] == ex.build_name(key), row)
        mod = reg.module("ffmpeg")
        # One picture at a time, one decoding thread unless every core is
        # chosen: a stand-in FFmpeg that notes its arguments and overlaps
        import threading as th
        log_path = os.path.join(tmp, "calls")
        fake = os.path.join(tmp, "fake-ffmpeg")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\necho start \"$*\" >> " + log_path
                    + "\nsleep 0.3\necho end >> " + log_path
                    + "\nprintf '\\377\\330jpeg'\n")
        os.chmod(fake, 0o755)
        real_prog, mod.PROGRAM = mod.PROGRAM, fake
        real_reg = ex.REGISTRY
        ex.REGISTRY = reg
        try:
            real_cores = mod._all_cores
            mod._all_cores = lambda: False
            got = []
            ts = [th.Thread(target=lambda: got.append(
                mod.snapshot("rtsp://cam/x", 10))) for _ in range(2)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            calls = open(log_path).read().split("\n")
            check("two pictures at once: one after the other",
                  [c.split(" ")[0] for c in calls if c] ==
                  ["start", "end", "start", "end"] and len(got) == 2, calls)
            check("...one decoding thread", "-threads 1" in calls[0], calls)
            mod._all_cores = lambda: True
            open(log_path, "w").close()
            mod.snapshot("rtsp://cam/x", 10)
            check("...every core on a computer with memory to spare",
                  "-threads" not in open(log_path).read())
            mod._all_cores = real_cores
            check("...worked out from the computer's memory (yes or no)",
                  mod._all_cores() in (True, False))
            real_limit, mod._limit_mb = mod._limit_mb, lambda: 256
            check("...a container limited to 256 MB: one core, whatever "
                  "the computer has", mod._all_cores() is False)
            mod._limit_mb = real_limit
            # A build this processor can't run: stopped by the system
            # (illegal instruction), or not startable at all
            def why(body):
                with open(fake, "wb") as f:
                    f.write(body)
                try:
                    mod.snapshot("rtsp://cam/x", 10)
                except RuntimeError as e:
                    return str(e)
                return ""
            # A damaged first frame: FFmpeg says so, and calls it a success
            def picture(second):
                with open(fake, "w") as f:
                    f.write("#!/bin/sh\necho start \"$*\" >> " + log_path
                            + "\ncase \"$*\" in *nokey*) " + second
                            + ";; esac\necho '[h264 @ 0x1] error while "
                            "decoding MB 61 31, bytestream -9' >&2\n"
                            "printf '\\377\\330smeared'\n")
                open(log_path, "w").close()
                got = mod.snapshot("rtsp://cam/x", 10)
                return got[2:], open(log_path).read().count("start")
            check("a damaged frame: another one is taken",
                  picture("printf '\\377\\330whole'; exit 0")
                  == (b"whole", 2))
            check("...the damaged one when there's no other",
                  picture("exit 1") == (b"smeared", 2))
            with open(fake, "w") as f:
                f.write("#!/bin/sh\necho start >> " + log_path
                        + "\necho '[h264 @ 0x1] decode_slice_header error\n"
                        "[h264 @ 0x1] no frame!\nInvalid data found when "
                        "processing input' >&2\nprintf '\\377\\330whole'\n")
            open(log_path, "w").close()
            check("...joining the middle of a stream isn't damage: one take",
                  mod.snapshot("rtsp://cam/x", 10)[2:] == b"whole"
                  and open(log_path).read().count("start") == 1)
            said = why(b"#!/bin/sh\nkill -ILL $$\n")
            check("a program the system stops (illegal instruction): "
                  "said plainly, not 'no picture'",
                  "doesn't run on this computer" in said, said)
            said = why(b"\x7fELF-not-a-program")
            check("...and one that can't be started at all",
                  "doesn't run on this computer" in said, said)
            said = why(b"#!/bin/sh\nkill -KILL $$\n")
            check("...one the system kills (out of memory): said as that, "
                  "not as the wrong build",
                  "lack of memory" in said and "install" not in said, said)
        finally:
            mod.PROGRAM = real_prog
            ex.REGISTRY = real_reg
        check("the plugin finds its program", mod is not None
              and mod.program() == exe)
        real = ex.REGISTRY
        ex.REGISTRY = reg
        try:
            total = entry["size"] + len(gz)
            want = f"{total / 1024:.0f} KB" if total < 1024 * 1024 \
                else f"{total / 1024 / 1024:.1f} MB"
            check("its size, with this computer's build", ex.size_text(
                "ffmpeg") == want, ex.size_text("ffmpeg"))
        finally:
            ex.REGISTRY = real
        bad = dict(entry, builds={key: dict(entry["builds"][key],
                                            sha256="0" * 64)})
        reg2 = ex.Registry(os.path.join(tmp, "ext2"), dev=False,
                           opener=opener, catalog={"ffmpeg": bad})
        reg2.ref = ""
        check("a build whose checksum doesn't match: refused, nothing "
              "installed", _raises(lambda: reg2.install("ffmpeg"))
              and not reg2.installed("ffmpeg"))
        # From a folder at hand (an image built offline): its program
        # from the release's file beside the plugin's own
        src = os.path.join(tmp, "src")
        os.makedirs(src)
        for n, v in files.items():
            with open(os.path.join(src, n), "wb") as f:
                f.write(v)
        reg4 = ex.Registry(os.path.join(tmp, "ext4"), dev=False,
                           catalog={"ffmpeg": entry})
        check("from a folder without the program's file: says so, "
              "nothing installed",
              _raises(lambda: reg4.install_files("ffmpeg", src))
              and not reg4.installed("ffmpeg"))
        with open(os.path.join(src, f"ffmpeg-{key}.gz"), "wb") as f:
            f.write(gz)
        reg4.install_files("ffmpeg", src)
        prog = os.path.join(tmp, "ext4", "ffmpeg", "bin", "ffmpeg")
        check("...with it: installed, the program unpacked and runnable",
              reg4.installed("ffmpeg") and os.access(prog, os.X_OK))
        # An install stopped between its two renames: the old one back
        home = os.path.join(tmp, "ext4", "ffmpeg")
        os.replace(home, home + ".old")
        reg5 = ex.Registry(os.path.join(tmp, "ext4"), dev=False,
                           catalog={"ffmpeg": entry})
        reg5.configure(os.path.join(tmp, "ext4"))
        check("an install a power cut stopped halfway (only <id>.old "
              "left): put back at the next start",
              os.path.isdir(home) and not os.path.exists(home + ".old")
              and reg5.installed("ffmpeg"))
        none = dict(entry, builds={})
        reg3 = ex.Registry(os.path.join(tmp, "ext3"), dev=False,
                           opener=opener, catalog={"ffmpeg": none})
        reg3.ref = ""
        check("no build for this kind of computer: says so",
              _raises(lambda: reg3.install("ffmpeg")))
    check("the kinds of computer, as Python runs",
          ex.build_key() in ex.BUILD_NAMES)


def test_retired():
    print("A plugin that is no longer part of Pushraker")
    with tempfile.TemporaryDirectory() as home:
        for name in ("bmcu", "afc", "mine"):
            os.makedirs(os.path.join(home, name))
            open(os.path.join(home, name, "__init__.py"), "w").close()
        reg = ex.Registry(dev=False)
        reg.configure(home)
        check("BMCU-Klipper's is taken off, and nothing else",
              sorted(os.listdir(home)) == ["afc", "mine"]
              and "bmcu" not in reg.plugin_ids(), os.listdir(home))
        # Its settings and its password too, as when it is uninstalled
        reg._save_state({"options": {"home_assistant": {"server": "h"},
                                     "mine": {"x": 1}},
                         "disabled": ["bmcu", "afc"]})
        reg._save_secrets({"home_assistant": {"password": "pw"},
                           "mine": {"token": "t"}})
        third = os.path.join(home, "third_party", "home_assistant")
        os.makedirs(third)
        reg.configure(home)
        check("somebody else's plugin by that name keeps its settings",
              reg.secret("home_assistant", "password") == "pw")
        os.rmdir(third)
        reg.configure(home)
        got = reg._state(), reg._secrets()
        check("its settings and password go with it, no other's",
              got == ({"options": {"mine": {"x": 1}}, "disabled": ["afc"]},
                      {"mine": {"token": "t"}}), got)
        reg._save_secrets({"home_assistant": {"password": "made-up-1"},
                           "obico": {"token": "made-up-2"}})
        ex.Registry(dev=False).configure(home)
        check("a removed plugin's password goes too, another's stays",
              reg._secrets() == {"obico": {"token": "made-up-2"}},
              reg._secrets())
        reg._save_secrets({"home_assistant": {"password": "made-up-1"}})
        own = os.path.join(home, "third_party", "home_assistant")
        os.makedirs(own)
        with open(os.path.join(own, "__init__.py"), "w"):
            pass
        with open(os.path.join(own, "plugin.json"), "w") as f:
            f.write('{"id": "home_assistant", "name": "x"}')
        other = ex.Registry(dev=False)
        other.configure(home)
        check("...someone else's plugin of that name keeps its own",
              other.installed("home_assistant")
              and other.secret("home_assistant", "password") == "made-up-1",
              (other.installed("home_assistant"), other._secrets()))
    # An update still being tried: the version before, put back, has it
    # (pip's copy beside the package, and install.py's lib.old)
    here, seen = ex.HERE, []
    try:
        for before in ("lib/pushraker.before", "lib.old"):
            with tempfile.TemporaryDirectory() as top:
                ex.HERE = os.path.join(top, "lib", "pushraker")
                home = os.path.join(top, "extensions")
                for d in (ex.HERE, os.path.join(home, "bmcu"),
                          os.path.join(top, before)):
                    os.makedirs(d)
                reg = ex.Registry(dev=False)
                reg.configure(home)
                tried = os.listdir(home)
                os.rmdir(os.path.join(top, before))
                reg.configure(home)
                seen.append((tried, os.listdir(home)))
    finally:
        ex.HERE = here
    check("...not while the version before can still come back, then gone",
          seen == [(["bmcu"], [])] * 2, seen)


def test_exits():
    print("A plugin that calls exit() while it is loaded")
    with tempfile.TemporaryDirectory() as d:
        reg = ex.Registry(catalog={})
        with open(os.path.join(d, "__init__.py"), "w") as f:
            f.write("import sys\nsys.exit(3)\n")
        reg.location = lambda _id: d
        reg.disabled = lambda _id: False
        try:
            got = reg.module("exits")
        except SystemExit:
            got = "ended"
        check("Pushraker goes on without it, and says why", got is None
              and "SystemExit" in reg._failed.get("exits", ""), got)


def test_history_is_installable():
    """The version history and the folders: a version number stands for one
    set of files, and one recorded from files no commit ever held is
    recorded again."""
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import catalog
    print("The version history's versions")
    with open(os.path.join(ROOT, "extensions-history.json")) as f:
        versions = json.load(f)["versions"]
    changed = []
    for v in versions:
        d = os.path.join(ROOT, catalog._folder(v))
        man = ex._read_manifest(d) if os.path.isdir(d) else None
        if not man or man["version"] != v["version"] or \
                not catalog.files_at(v, v.get("commit")):
            continue
        now = {k: h for k, (h, _n) in catalog.files_of(d).items()}
        if now != v["files"]:
            changed.append(f"{v['id']} {v['version']}")
    check("files changed: the version number is raised", not changed, changed)
    now = {k: h for k, (h, _n) in catalog.files_of(
        os.path.join(ROOT, "plugins", "ace")).items()}
    entry = dict(ex._read_manifest(os.path.join(ROOT, "plugins", "ace")),
                 files=now)
    stale = dict(entry, files=dict(now, **{"__init__.py": "0" * 64}),
                 commit="0" * 40)
    keep, git = catalog.HISTORY, catalog._git
    # (as with the whole git history, which a test's clone may not have:
    # nothing is judged without it)
    catalog._git = lambda *args: subprocess.CompletedProcess(
        args, 0, b"false\n") if "--is-shallow-repository" in args \
        else git(*args)
    with tempfile.TemporaryDirectory() as tmp:
        catalog.HISTORY = os.path.join(tmp, "history.json")
        try:
            with open(catalog.HISTORY, "w") as f:
                json.dump({"versions": [stale]}, f)
            catalog.add_history({"extensions": [entry]})
            with open(catalog.HISTORY) as f:
                after = json.load(f)["versions"]
        finally:
            catalog.HISTORY, catalog._git = keep, git
    check("one no commit holds is recorded again",
          len(after) == 1 and after[0]["files"] == now,
          after[0]["files"].get("__init__.py"))


def test_written_before_replacing():
    """Every file of an install is on the disk (fsync) before its folder
    takes the place of the version that was there."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        reg = ex.Registry(tmp, dev=False, catalog={})
        dest = os.path.join(tmp, "x")
        synced, order = [], []
        real_fsync, real_replace = os.fsync, os.replace
        def fsync(fd):
            synced.append(fd)
            order.append("sync")
            return real_fsync(fd)
        def replace(a, b):
            order.append("rename")
            return real_replace(a, b)
        os.fsync, os.replace = fsync, replace
        try:
            reg._write(dest, {"__init__.py": b"1", "a/b.py": b"2"})
            reg._write(dest, {"__init__.py": b"3", "a/b.py": b"4"})
        finally:
            os.fsync, os.replace = real_fsync, real_replace
        check("an install's files are on the disk before they replace "
              "the earlier version (a power cut just after an update)",
              len(synced) == 4 and order[:2] == ["sync", "sync"]
              and "rename" not in order[:2]
              and order[-3:-1] != ["sync", "sync"]
              and open(os.path.join(dest, "a", "b.py"), "rb").read() == b"4")


if __name__ == "__main__":
    run_tests()
    test_builds()
    test_other_python()
    test_replaced_never_installed()
    test_harnesses_other()
    test_odd_manifests()
    test_build_keys()
    test_plugin_options()
    test_earlier_copy()
    test_retired()
    test_written_before_replacing()
    test_exits()
    test_history_is_installable()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
