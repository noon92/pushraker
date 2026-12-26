# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Waiting for a page in a browser, for the page tests.

settle(pg, 1500) waits until the page has nothing left to do by itself, and
at most 1500 ms: no request on its way, no timer (setTimeout, setInterval)
that is up within that time, no picture or script loading, no animation that ends in it, no
scrolling,
and nothing changed on it for a moment. What such a page doesn't show
then, it wouldn't show after 1500 ms either, so a check that something does
NOT happen means as much as after the whole wait. (Not seen: what
a server does by itself. Where a check is about that, pg.wait_for_timeout
is right. With a clock of the test's own, pg.clock, it waits in full.)

Pages have to be opened through watched(browser). With SETTLE=1, what kept
one busy to the end is printed."""

import os
import time

WATCH = r"""(() => {
if (window.__busy) return;
const now = performance.now.bind(performance), at = () => now();
const s = {asked: 0, timers: new Map(), loading: new Set(), last: at()};
const touch = () => { s.last = at(); };
const ask = window.fetch;
if (ask) window.fetch = function (...a) {
    s.asked++;
    const over = () => { s.asked--; touch(); };
    let p;
    try { p = ask.apply(this, a); } catch (e) { over(); throw e; }
    p.then(over, over);
    return p;
};
const send = XMLHttpRequest.prototype.send;
XMLHttpRequest.prototype.send = function (...a) {
    s.asked++;
    this.addEventListener('loadend', () => { s.asked--; touch(); });
    return send.apply(this, a);
};
const set = window.setTimeout, clear = window.clearTimeout;
window.setTimeout = function (f, ms, ...more) {
    const id = set.call(window, function (...x) {
        s.timers.delete(id);
        touch();
        if (typeof f === 'function') return f.apply(this, x);
        return (0, eval)(f);
    }, ms, ...more);
    s.timers.set(id, at() + (+ms || 0));
    return id;
};
// (a poll that goes on until something is there: 'a timer' all the while)
const every = window.setInterval, stop = window.clearInterval, polls = new Map();
window.setInterval = function (f, ms, ...more) {
    const id = every.call(window, f, ms, ...more);
    polls.set(id, +ms || 0);
    return id;
};
window.clearInterval = function (id) { polls.delete(id); return stop.call(window, id); };
window.clearTimeout = function (id) { s.timers.delete(id); return clear.call(window, id); };
const loads = n => {
    if (n.nodeType !== 1) return;
    for (const e of [n, ...n.querySelectorAll('script[src],link[rel=stylesheet]')])
        if (e.matches('script[src],link[rel=stylesheet]')) s.loading.add(e);
};
const watch = () => new MutationObserver(all => {
    touch();
    for (const m of all) m.addedNodes.forEach(loads);
}).observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
watch();
for (const k of ['load', 'error'])
    document.addEventListener(k, e => { s.loading.delete(e.target); touch(); }, true);
document.addEventListener('scroll', touch, true);
const busy = (end, ms) => {
    if (document.readyState !== 'complete') return 'the page loads';
    if (s.asked > 0) return 'a request';
    for (const due of s.timers.values()) if (due <= end) return 'a timer';
    for (const ms_ of polls.values()) if (ms_ <= ms) return 'a poll';
    for (const e of s.loading) { if (e.isConnected) return 'a script'; }
    for (const i of document.images)
        if (!i.complete && i.loading !== 'lazy') return 'a picture';
    for (const a of document.getAnimations())
        if (a.playState === 'running' && a.effect
            && a.effect.getComputedTiming().endTime - a.currentTime <= end - at()) return 'an animation';
    if (at() - s.last < 90) return 'a change';
    return '';
};
// Settled, or `ms` over: what it still did, '' when nothing
window.__busy = ms => new Promise(done => {
    const end = at() + ms;
    let calm = 0;
    const look = () => {
        const why = busy(end, ms);
        calm = why ? 0 : calm + 1;
        // (twice, two frames apart: what is drawn is drawn)
        if (calm > 2 || at() >= end) return done(why);
        set.call(window, look, 20);
    };
    set.call(window, look, 20);
});
})();"""


def watched(browser):
    """The browser, whose pages settle() can ask."""
    page, context = browser.new_page, browser.new_context

    def new_page(**kw):
        pg = page(**kw)
        pg.context.add_init_script(WATCH)
        return pg

    def new_context(**kw):
        c = context(**kw)
        c.add_init_script(WATCH)
        return c
    browser.new_page, browser.new_context = new_page, new_context
    return browser


def settle(pg, ms):
    """Until the page has nothing left to do, at most `ms`."""
    end = time.monotonic() + ms / 1000
    while True:
        left = (end - time.monotonic()) * 1000
        if left <= 0:
            return
        try:
            why = pg.evaluate(
                "ms => window.__busy && !window.__pwClock ? window.__busy(ms)"
                " : '-'", left)
            if why == "-":
                pg.wait_for_timeout(left)
            elif why and os.environ.get("SETTLE"):
                print(f"  (after {ms} ms still {why})")
            return
        except Exception as e:
            # (another page came meanwhile: that one, then)
            if "context" not in str(e) and "navigat" not in str(e):
                raise
            pg.wait_for_timeout(min(left, 50))
