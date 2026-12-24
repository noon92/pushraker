# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The camera bridge's page: one page for standalone and for a printer's
own Pushraker. It asks for `live.mp4`, `live.mjpeg` and `live.why` beside
its own address, whoever serves them."""

from html import escape as html_escape

from . import i18n

# The camera bridge's page. The camera's own video where there is one
# and this browser can play it (live.mp4: fragmented MP4 fed to the
# browser's Media Source, the iPhone's Managed Media Source); otherwise,
# and whenever the video fails, the pictures (live.mjpeg), about one a
# second. When no picture comes either, the reason (live.why).
LIVE_JS = r"""
(function () {
  var PICTURES = __PICTURES__;
  var img = document.querySelector('img'), video = null, stopped = false, timer = 0, ac = null;
  var wait = document.getElementById('wait'), failed = false;
  // The wheel turns until the first picture is there (or the reason is)
  function shown() { if (wait) { wait.remove(); wait = null; } }
  function fail() {
    if (failed) return;
    failed = true;
    function say(t) {
      shown();
      var p = document.createElement('p');
      p.textContent = t || T('live.none');
      if (video) video.remove();
      img.replaceWith(p);
    }
    fetch('live.why').then(function (r) { return r.ok ? r.text() : ''; }).then(say, function () {
      say(T('live.unanswered'));
    });
  }
  img.onerror = fail;
  img.onload = shown;
  // (a browser that says nothing of a picture stream's first picture is
  // asked; none of any kind in 40 seconds: the reason)
  var look = setInterval(function () {
    if ((!img.hidden && img.naturalWidth) || (video && video.videoWidth)) shown();
    if (!wait) clearInterval(look);
  }, 500);
  setTimeout(function () { if (wait) fail(); }, 40000);
  function pictures() {
    if (stopped) return;
    stopped = true;
    // (where there are no pictures to fall back on, a printer's own
    // Pushraker: the reason)
    if (!PICTURES) { clearInterval(timer); try { if (ac) ac.abort(); } catch (e) {} return fail(); }
    clearInterval(timer);
    try { if (ac) ac.abort(); } catch (e) {}
    if (video) video.remove();
    img.hidden = false;
    img.src = 'live.mjpeg';
    // (pictures that end before the first one say nothing to the page:
    // if a reason is known by now, it's said now)
    setTimeout(function () {
      if (!wait || failed) return;
      fetch('live.why').then(function (r) { return r.ok ? r.text() : ''; }).then(function (t) {
        if (t && wait) fail();
      }, function () {});
    }, 3000);
  }
  // (the iPhone has only the managed kind)
  var MS = window.MediaSource || window.ManagedMediaSource;
  if (!MS || !window.fetch || !window.AbortController || !window.ReadableStream) return pictures();
  ac = new AbortController();
  fetch('live.mp4', { signal: ac.signal, credentials: 'same-origin' }).then(function (r) {
    var mime = r.headers.get('Content-Type') || '';
    if (!r.ok || !r.body || !MS.isTypeSupported(mime)) return pictures();
    var ms = new MS(), queue = [], sb = null, got = 0;
    video = document.createElement('video');
    video.muted = true; video.autoplay = true; video.playsInline = true;
    video.setAttribute('playsinline', ''); video.setAttribute('muted', '');
    video.disableRemotePlayback = true;
    video.onerror = pictures;
    img.hidden = true;
    document.body.appendChild(video);
    video.src = URL.createObjectURL(ms);
    function feed() {
      if (stopped || !sb || sb.updating || !queue.length) return;
      // (taken off the queue once it's in: one the browser had no room
      // for is given again after the trim)
      try { sb.appendBuffer(queue[0]); queue.shift(); }
      catch (e) { if (!(e && e.name === 'QuotaExceededError' && trim(true))) pictures(); }
    }
    // Only the last half minute is kept; whether anything is being removed
    function trim(all) {
      if (!sb || sb.updating || !sb.buffered.length) return false;
      var from = sb.buffered.start(0), to = video.currentTime - (all ? 2 : 30);
      if (to > from) { try { sb.remove(from, to); return true; } catch (e) {} }
      return false;
    }
    ms.addEventListener('sourceopen', function () {
      if (sb) return;
      try { sb = ms.addSourceBuffer(mime); } catch (e) { return pictures(); }
      sb.addEventListener('updateend', function () { if (queue.length) feed(); else trim(false); });
      sb.addEventListener('error', pictures);
      feed();
    });
    // Kept at the newest video: a start behind, or a stall, jumps ahead
    timer = setInterval(function () {
      var b = video.buffered;
      if (!b.length) return;
      var s = b.start(b.length - 1), e = b.end(b.length - 1);
      if (video.currentTime < s || e - video.currentTime > 8) video.currentTime = Math.max(s, e - 2);
      if (video.paused) { var p = video.play(); if (p && p.catch) p.catch(function () {}); }
    }, 1000);
    // No video in 20 seconds: the pictures
    setTimeout(function () { if (!stopped && !video.videoWidth) pictures(); }, 20000);
    var rd = r.body.getReader();
    (function read() {
      rd.read().then(function (x) {
        if (stopped) return;
        if (x.done) return pictures();
        queue.push(x.value); got += x.value.length;
        feed(); read();
      }).catch(pictures);
    })();
  }).catch(pictures);
})();
"""


HEAD = (
    "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
    "<meta name=\"viewport\" content=\"width=device-width, "
    "initial-scale=1\"><title>__NAME__</title><style>"
    "html,body{margin:0;height:100%;background:#000}"
    "img,video{width:100%;height:100%;object-fit:contain;"
    "display:block}"
    # (hidden means hidden: display:block above would show it,
    # an empty picture filling the page with the video under it)
    "[hidden]{display:none!important}"
    "p{color:#ddd;font:16px sans-serif;padding:24px;margin:0}"
    # (the wheel while the camera loads)
    "#wait{position:fixed;left:50%;top:50%;width:36px;height:36px;"
    "margin:-21px 0 0 -21px;border:3px solid #555;"
    "border-top-color:#ddd;border-radius:50%;"
    "animation:turn 1s linear infinite}"
    "@keyframes turn{to{transform:rotate(360deg)}}"
    "</style></head><body>")


def _made(html: str, title: str) -> str:
    # (served apart from the settings page: with its own texts only. The
    # name goes in last: it is the user's, never a text's key)
    return i18n.localize(html, only="live.").replace(
        "{name}", "__NAME__").replace("__NAME__", html_escape(title))


def nothing(title: str, why: str) -> str:
    """The page for a printer with no live view: only the reason."""
    return _made(HEAD + "<p>__WHY__</p></body></html>", title).replace(
        "__WHY__", html_escape(why))


def page(title: str, pictures: bool = True) -> str:
    """The page, for a printer named `title`. pictures: whether there are
    pictures (live.mjpeg) to fall back on when the video can't be played;
    without them (a printer's own Pushraker, where decoding every picture
    would take a processor core) the reason is said instead."""
    js = LIVE_JS.replace("__PICTURES__", "true" if pictures else "false")
    return _made(
        HEAD + "<div id=\"wait\" role=\"status\" "
        "aria-label=\"[[t:livepage.loading]]\"></div>"
        "<img hidden alt=\"[[t:livepage.picture]]\"><script>" + js +
        "</script></body></html>", title)
