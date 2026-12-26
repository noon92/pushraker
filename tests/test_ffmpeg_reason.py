# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The FFmpeg plugin's live video: when FFmpeg ends by itself, the camera
bridge says why (FFmpeg's last line), every time: its words are read on
another thread, which has to be heard out first."""

import importlib.util
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

TIMES = 300


def main() -> int:
    if os.name == "nt":
        print("  skip  a stand-in program (a shell script)")
        return 0
    spec = importlib.util.spec_from_file_location("ffmpeg_plugin", os.path.join(
        os.path.dirname(HERE), "plugins", "ffmpeg", "__init__.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with tempfile.TemporaryDirectory() as tmp:
        mod.PROGRAM = os.path.join(tmp, "ffmpeg")
        with open(mod.PROGRAM, "w") as f:
            f.write("#!/bin/sh\necho '[rtsp @ 0x55] method DESCRIBE failed: "
                    "401 Unauthorized' >&2\nexit 1\n")
        os.chmod(mod.PROGRAM, 0o755)
        said = set()
        for _ in range(TIMES):
            try:
                list(mod._stream(["-i", "rtsp://u:pw@camera/x"],
                                 lambda: False, 20., "pw", [0.]))
                said.add("(no error)")
            except RuntimeError as e:
                said.add(str(e))
    ok = said == {"method DESCRIBE failed: 401 Unauthorized"}
    print(f"  {'ok  ' if ok else 'FAIL'}  FFmpeg ended by itself {TIMES} "
          f"times: its reason each time ({sorted(said)})")
    print(f"\n{int(ok)} passed, {int(not ok)} failed")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
