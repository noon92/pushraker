# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In Docker, Pushraker runs as whoever owns its data folder.

A container starts as root. Pushraker needs none of root's rights, and a
plugin somebody added (or a mistake of Pushraker's own) then has them too,
on the host's network. So before anything else is loaded it becomes the
data folder's owner:

- a new install: the image's own user, "pushraker" (a new Docker volume
  takes the folder as the image has it, that user's);
- a folder of the computer's own given with -v: the user it belongs to
  there, so the files stay that user's to edit;
- an install from before this, whose folder and files are root's: root,
  as it always ran. Nothing is handed over to anybody: Pushraker never
  locks itself out of its settings. (To change one over, stop it and
  give the whole folder to another user: chown -R.)

It stays root as well when anything in the folder is somebody else's (it
couldn't write it), when Tailscale's socket is there (adding routes is
for root), and when it is given a port below 1024 (only root may listen
on one). With docker run --user it is that user from the start, and
none of this applies.
"""

from __future__ import annotations

import os
from typing import Optional, Tuple

# (tailscale.SOCKET, not imported: that brings aiohttp in before the change)
TAILSCALE = os.environ.get("PUSHRAKER_TAILSCALE_SOCKET",
                           "/var/run/tailscale/tailscaled.sock")
# A folder with more in it than this isn't walked to the end: as root
MOST = 200000


def owner(data_dir: str, port: int = 0) -> Optional[Tuple[int, int]]:
    """The user and group to run as, or None for staying as it is.
    port: the one asked for when started (0: Pushraker's own)."""
    if os.environ.get("PUSHRAKER_DOCKER") != "1" or \
            not hasattr(os, "geteuid") or os.geteuid() != 0:
        return None
    if 0 < port < 1024:
        return None
    try:
        st = os.stat(data_dir)
    except OSError:
        return None
    if st.st_uid == 0 or os.path.exists(TAILSCALE):
        return None
    seen = 0
    pending = [data_dir]
    try:
        while pending:
            with os.scandir(pending.pop()) as entries:
                for e in entries:
                    seen += 1
                    if seen > MOST or \
                            e.stat(follow_symlinks=False).st_uid != st.st_uid:
                        return None
                    if e.is_dir(follow_symlinks=False):
                        pending.append(e.path)
    except OSError:
        return None
    return st.st_uid, st.st_gid


def become(data_dir: str, port: int = 0) -> Optional[int]:
    """Run as the data folder's owner from here on (see above). Returns
    the user's number, or None when nothing changed. Before any thread or
    connection exists."""
    who = owner(data_dir, port)
    if who is None:
        return None
    import pwd              # (Windows has none)
    uid, gid = who
    try:
        home = pwd.getpwuid(uid).pw_dir
    except KeyError:
        home = "/tmp"       # (a user of the computer's, unknown in here)
    try:
        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
    except OSError:
        # (a container without the right to: root as before. The user is
        # changed last, so until then root can still write everything)
        return None
    os.environ["HOME"] = home
    return uid
