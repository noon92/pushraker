"""Installs the test version of Pushraker that is on this branch, on a printer.
Not a release. Run on the printer as root; settings are kept."""
import hashlib
import os
import subprocess
import sys
import tempfile
import urllib.request

RAW = "https://raw.githubusercontent.com/noon92/pushraker/"
WHEEL = "pushraker-0.5.0b3.dev2-py3-none-any.whl"
SHA256 = "5b9c6c548427188d48eebb5e1f2928eb27c7a57851c388ea6b8649ef29d3559d"


def get(path):
    with urllib.request.urlopen(RAW + path, timeout=120) as r:
        return r.read()


with tempfile.TemporaryDirectory() as folder:
    wheel = get("hi-test/" + WHEEL)
    if hashlib.sha256(wheel).hexdigest() != SHA256:
        sys.exit("The download is damaged: nothing was changed. Run it again.")
    paths = [os.path.join(folder, n) for n in ("install.py", WHEEL)]
    for path, data in zip(paths, (get("architecture/install/install.py"), wheel)):
        with open(path, "wb") as f:
            f.write(data)
    sys.exit(subprocess.call([sys.executable, paths[0], "--wheel", paths[1]]
                             + sys.argv[1:]))
