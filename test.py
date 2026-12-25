"""Installs the test version of Pushraker that is on this branch, on a printer.
Not a release. Run on the printer as root; settings are kept."""
import hashlib
import os
import subprocess
import sys
import tempfile
import urllib.request

RAW = "https://raw.githubusercontent.com/noon92/pushraker/"
WHEEL = "pushraker-0.5.0b3.dev1-py3-none-any.whl"
SHA256 = "5a2da176fa08633fe5aa88dc2763b87a3299bd5aee42b6a97e7ff84ca97b1d03"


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
