# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The camera bridge for a camera that only sends RTSP (standalone): the
camera's stream on a page of pushraker's own, since no browser opens
RTSP. Through the FFmpeg plugin: the camera's own video passed on as it
is (nothing decoded here, next to no processor time), or, for a browser
that can't play it, a picture about once a second. One FFmpeg for each
however many watch, running only while someone does, at the lowest CPU
priority (the plugin starts it so)."""

from __future__ import annotations

import asyncio
import inspect
import logging
import urllib.parse
from typing import Any, Callable, List, Optional

from . import extensions

NO_FFMPEG = ("this camera needs the FFmpeg plugin "
             "(Pushraker › Plugins and harnesses)")
OLD_FFMPEG = ("this needs a newer FFmpeg plugin: update it "
              "(Pushraker › Plugins and harnesses)")
# The stretches of video kept for a viewer who's a moment behind
VIDEO_KEPT = 4


def plugin(needs: str) -> Any:
    """The FFmpeg plugin's module, when it's installed and has `needs`
    (frames, video). Raises with what to do when it isn't or hasn't."""
    reg = extensions.REGISTRY
    mod = reg.module("ffmpeg") if reg.installed("ffmpeg") else None
    if mod is None or not mod.program():
        raise RuntimeError(NO_FFMPEG)
    if not hasattr(mod, needs):
        raise RuntimeError(OLD_FFMPEG)
    return mod


class RtspLive:
    """One RTSP camera's live view. address(): its rtsp:// or rtsps://
    address now ("" when the camera chosen isn't one any more)."""

    def __init__(self, address: Callable[[], str]) -> None:
        self.address = address
        self._closing = False
        self._viewers = 0
        self._task: Optional[asyncio.Task] = None
        self._frame = b""
        self._frame_n = 0
        self._cond: Optional[asyncio.Condition] = None
        self._vviewers = 0
        self._vtask: Optional[asyncio.Task] = None
        self._vstart: Optional[tuple] = None
        self._vparts: List[tuple] = []
        self._vn = 0
        # Why each last stopped ("": it didn't, or was closed)
        self.live_error = ""
        self.video_error = ""
        # What FFmpeg warned of while passing the video on (its last
        # lines): for looking into a bad picture
        self.video_notes: List[str] = []

    def _c(self) -> asyncio.Condition:
        if self._cond is None:
            self._cond = asyncio.Condition()
        return self._cond

    @staticmethod
    def _secret(url: str) -> str:
        try:
            return urllib.parse.urlsplit(url).password or ""
        except ValueError:
            return ""

    def close(self) -> None:
        self._closing = True

    async def live(self) -> Any:
        """The camera's pictures, about one a second, each a JPEG."""
        self._viewers += 1
        try:
            if self._task is None or self._task.done():
                self._task = asyncio.ensure_future(self._run(
                    "frames", lambda: self._viewers <= 0))
            task = self._task
            seen = self._frame_n
            while not self._closing:
                async with self._c():
                    await self._c().wait_for(
                        lambda: self._frame_n != seen or task.done())
                if self._frame_n == seen:
                    break           # the camera stopped
                seen = self._frame_n
                yield self._frame
        finally:
            self._viewers -= 1

    async def live_video(self) -> Any:
        """The camera's own video: first (mime, header), then stretches
        of fragmented MP4, each starting with a whole picture. Ends at
        once, video_error saying why, when there's none."""
        self._vviewers += 1
        try:
            if self._vtask is None or self._vtask.done():
                self._vstart, self._vparts = None, []
                self._vtask = asyncio.ensure_future(self._run(
                    "video", lambda: self._vviewers <= 0))
            task = self._vtask
            async with self._c():
                await self._c().wait_for(
                    lambda: self._vstart is not None or task.done())
            if self._vstart is None:
                return
            yield self._vstart
            seen = self._vparts[-1][0] - 1 if self._vparts else self._vn
            while not self._closing:
                async with self._c():
                    await self._c().wait_for(
                        lambda: self._vn > seen or task.done())
                new = [x for x in self._vparts if x[0] > seen]
                if not new:
                    break
                for n, part in new:
                    seen = n
                    yield part
        finally:
            self._vviewers -= 1

    async def _run(self, what: str, idle: Callable[[], bool]) -> None:
        """One FFmpeg's output (what: frames or video) to everyone
        watching, until nobody is."""
        loop = asyncio.get_event_loop()
        q: "asyncio.Queue[Any]" = asyncio.Queue()
        url = self.address()

        def stop() -> bool:
            return idle() or self._closing

        def pump() -> None:
            why = ""
            try:
                if not url.lower().startswith(("rtsp://", "rtsps://")):
                    raise RuntimeError("the camera chosen doesn't send "
                                       "RTSP")
                source = getattr(plugin(what), what)
                more = {}
                if what == "video" and "notes" in inspect.signature(
                        source).parameters:
                    more["notes"] = self.video_notes
                for item in source(url, stop, secret=self._secret(url),
                                   **more):
                    loop.call_soon_threadsafe(q.put_nowait, item)
            except Exception as e:
                why = str(e)
                logging.info("[pushraker] camera bridge (%s): %s", what,
                             why)
            if what == "video":
                self.video_error = why
                if self.video_notes:
                    logging.info("[pushraker] camera bridge: FFmpeg said: "
                                 "%s", " | ".join(self.video_notes[-8:]))
            else:
                self.live_error = why
            loop.call_soon_threadsafe(q.put_nowait, None)
        fut = loop.run_in_executor(None, pump)
        while True:
            item = await q.get()
            if item is None:
                break
            async with self._c():
                if what == "frames":
                    self._frame, self._frame_n = item, self._frame_n + 1
                elif item[0] == "start":
                    self._vstart = (item[1], item[2])
                else:
                    self._vn += 1
                    self._vparts.append((self._vn, item[1]))
                    del self._vparts[:-VIDEO_KEPT]
                self._c().notify_all()
            if what == "frames":
                # (behind: only the newest picture matters)
                while q.qsize() > 1:
                    nxt = q.get_nowait()
                    if nxt is None:
                        q.put_nowait(None)
                        break
                    self._frame = nxt
        await fut
        async with self._c():
            if what == "video":
                self._vstart = None
            self._c().notify_all()
