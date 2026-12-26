"""Installs the test version of Pushraker that is on this branch, on a printer.
Not a release. Run on the printer as root; settings are kept."""
import hashlib
import os
import subprocess
import sys
import tempfile
import urllib.request

RAW = "https://raw.githubusercontent.com/noon92/pushraker/"
WHEEL = "pushraker-0.5.0b3.dev4-py3-none-any.whl"
SHA256 = "fcbc1b6a6ae88711b6eafb28f73471b6bf086ba9ef9b82f4d4f75db0941e0675"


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
