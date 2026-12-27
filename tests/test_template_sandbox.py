#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A template can't read the program's own values, on whichever Jinja this
Python has. Pushraker runs with the Jinja a printer already has (the
Creality Hi: 3.1.2), so the workflow runs this file with 3.0.0, 3.1.2 and
3.1.5 too: each let a text's format through another way.

  python3 tests/test_template_sandbox.py
"""

import os
import sys
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
warnings.simplefilter("ignore")

import jinja2  # noqa: E402
from pushraker import engine  # noqa: E402

_passes = _failures = 0
SECRET = "tk_made_up_for_this_test"
# What a format gets at when nothing stands in its way
READS = "{0.__class__.__init__.__globals__[sys].modules[os].environ" \
    "[PUSHRAKER_TEST_SECRET]}"
SHOWS = (SECRET, "__builtins__", "pushraker.engine", "<class", "<bound",
         "<module", "<code", "<frame")


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:400]}")


def rendered(text):
    job = engine.View(lambda p: {"name": "cube"} if not p else
                      ("cube" if p == ["name"] else None),
                      lambda p: False, lambda p: None, [], "job")
    try:
        return engine.render_vars(text, {"job": job})[0]
    except engine.TemplateError as e:
        return f"refused: {e}"


# Each reads the secret, or shows what leads to it, once a way is open
WAYS = {
    "|attr('format')":
        '{{ ("%s"|attr("format"))(job) }}' % READS,
    "|attr('format_map')":
        '{{ ("{a.__class__.__init__.__globals__}"|attr("format_map"))'
        '({"a": job}) }}',
    "|e|attr('format')":
        '{{ ("%s"|e|attr("format"))(job) }}' % READS,
    "format": '{{ "%s".format(job) }}' % READS,
    "format_map":
        '{{ "{a.__class__.__init__.__globals__}".format_map({"a": job}) }}',
    "['format']": '{{ "%s"["format"](job) }}' % READS,
    "format kept, then called":
        '{%% set f = "%s".format %%}{{ f(job) }}' % READS,
    "map(attribute='format')":
        '{%% for f in ["%s"]|map(attribute="format") %%}{{ f(job) }}'
        '{%% endfor %%}' % READS,
    "format from a dict":
        '{%% set f = "%s".format %%}{{ {"a": f}.get("a")(job) }}' % READS,
    "format of a namespace":
        '{{ "{0.__class__.__init__.__globals__}".format(namespace()) }}',
    "format of self":
        '{{ "{0._TemplateReference__context.environment.__class__}"'
        '.format(self) }}',
    "__class__":
        '{{ job.__class__ }}{{ ""["__class__"] }}{{ ""|attr("__class__") }}'
        '{{ [""]|map(attribute="__class__")|list }}',
    "__globals__":
        '{{ cycler.__init__.__globals__ }}{{ range.__globals__ }}'
        '{{ namespace.__init__.__globals__ }}',
    "_private":
        '{{ job._look }}{{ job|attr("_look") }}{{ job["_look"] }}'
        '{{ [job]|map(attribute="_look")|list }}',
    "a macro's function":
        '{% macro m() %}{% endmacro %}{{ m._func }}{{ m|attr("_func") }}'
        '{{ m.__call__.__globals__ }}',
    "a generator's frame":
        '{% set g = [1]|map("string") %}{{ g.gi_frame }}{{ g.gi_code }}'
        '{{ g|attr("gi_frame") }}',
    "a namespace's own dict":
        '{% set n = namespace(a=1) %}{{ n._Namespace__attrs }}'
        '{{ n|attr("_Namespace__attrs") }}',
    "by attribute=":
        '{{ [job]|selectattr("__class__")|list|length }}'
        '{{ [job]|max(attribute="__class__") }}'
        '{{ [job]|join(",", attribute="__class__") }}',
}


def run_sandbox_tests():
    print(f"\ntemplate sandbox, Jinja {jinja2.__version__}")
    os.environ["PUSHRAKER_TEST_SECRET"] = SECRET
    for name, text in WAYS.items():
        out = rendered(text)
        check(f"nothing of the program by {name}",
              not any(s in out for s in SHOWS), out)
    # A text's format handed on, to be called by Python itself: it read
    # the secret (its ":d" then said the secret was a text, not a number)
    for name, text in {
        "sort(key=)": '{%% set f = "%s".format %%}{%% set l = [job, job] %%}'
                      '{{ l.sort(key=f) }}' % READS.replace("]}", "]:d}"),
        "sort(key=) by |attr":
            '{%% set f = "%s"|attr("format") %%}{%% set l = [job, job] %%}'
            '{{ l.sort(key=f) }}' % READS.replace("]}", "]:d}"),
        # (an escaped text's format is another kind of method: let
        # through on Jinja 3.1.4 and older)
        "sort(key=), escaped":
            '{%% set f = ("%s"|e).format %%}{%% set l = [job, job] %%}'
            '{{ l.sort(key=f) }}' % READS.replace("]}", "]:d}"),
        "sort(key=), escaped, format_map":
            '{% set f = ("{a.__class__.__init__.__globals__[sys].modules'
            '[os].environ[PUSHRAKER_TEST_SECRET]:d}"|e).format_map %}'
            '{% set l = [{"a": job}] * 2 %}{{ l.sort(key=f) }}',
        "sort(key=), escaped, by |attr":
            '{%% set f = ("%s"|e)|attr("format") %%}'
            '{%% set l = [job, job] %%}'
            '{{ l.sort(key=f) }}' % READS.replace("]}", "]:d}"),
        "sort(key=), escaped, by ['format']":
            '{%% set f = ("%s"|e)["format"] %%}{%% set l = [job, job] %%}'
            '{{ l.sort(key=f) }}' % READS.replace("]}", "]:d}"),
        "sort(key=), by map(attribute=)":
            '{%% set f = ["%s"|e]|map(attribute="format")|first %%}'
            '{%% set l = [job, job] %%}'
            '{{ l.sort(key=f) }}' % READS.replace("]}", "]:d}"),
    }.items():
        out = rendered(text)
        check(f"a format handed to {name} reads nothing",
              "object of type 'str'" not in out and SECRET not in out, out)
    # A format is the checked one however a template gets it, so nothing
    # that isn't checked is left to hand on
    for text in ('{{ "{}".format }}', '{{ ("{}"|e).format }}',
                 '{{ "{}"["format_map"] }}', '{{ "{}"|attr("format") }}',
                 '{{ ["{}"|e]|map(attribute="format")|first }}'):
        out = rendered(text)
        check(f"never Python's own format: {text}",
              "built-in method" not in out and "bound method" not in out,
              out)
    # What a list is sorted by runs within the limits, like any call
    out = rendered('{% set l = [10000000] %}{{ l.sort(key="x".ljust) }}'
                   '{{ l }}')
    check("sort(key=) is held to a template's limits",
          out.startswith("refused:") and "100000" in out, out)
    for text in ('{{ "{:99999999}".format(1)|length }}',
                 '{{ ("{:99999999}"|e).format(1)|length }}'):
        out = rendered(text)
        check(f"a format's width is checked before it is made: {text}",
              out.startswith("refused:") and "1000" in out
              and "million" not in out, out)
    # What templates use keeps working
    for text, want in {
        '{{ "{} {a}".format(1, a=2) }}': "1 2",
        '{{ "{:>5}".format("x") }}': "    x",
        '{{ "{a}-{b}".format_map({"a": 1, "b": 2}) }}': "1-2",
        '{{ ("{}-{}"|attr("format"))(1, 2) }}': "1-2",
        '{{ "x"|attr("upper")() }}': "X",
        '{{ job|attr("name") }}': "cube",
        '{{ {"a": 1}|attr("a") }}|{{ job|attr("nope") }}': "n/a|n/a",
        '{{ [{"n": "b"}, {"n": "a"}]|sort(attribute="n")'
        '|map(attribute="n")|join(",") }}': "a,b",
        '{{ "%d of %d"|format(1, 2) }}': "1 of 2",
        '{{ ("<{}>"|e).format("<b>") }}': "&lt;&lt;b&gt;&gt;",
        '{% set f = "{:>3}".format %}{{ f("x") }}{{ f("y") }}': "  x  y",
        '{% macro size(x) %}{{ x|length }}{% endmacro %}'
        '{% set l = ["ccc", "a", "bb"] %}{{ l.sort(key=size) or "" }}'
        '{{ l|join(",") }}': "a,bb,ccc",
        '{% set l = ["b", "A", "c"] %}'
        '{{ l.sort(key="".join, reverse=true) or "" }}{{ l|join }}': "cbA",
    }.items():
        out = rendered(text)
        check(f"still works: {text}", out == want, out)
    os.environ.pop("PUSHRAKER_TEST_SECRET", None)


def run_memory_tests():
    print("Many new texts, each within the limit, all of them kept")
    names = [a + b for a in "bcdfg" for b in "hjkmpqvw"]
    for what, make in (("slices", "t[1:]"), ("+", 't+"a"'),
                       ("%", '"%sa"%t'), ("~", 't[:9000]~t[:9000]')):
        start = '"\U0001F600"*%d' % (99990 if what != "~" else 9500)
        text = "{%% set s=%s %%}{%% macro m(n,t) %%}" % start + "".join(
            "{%% set %s=%s %%}" % (n, make) for n in names) + \
            "{% if n %}{{ m(n-1,t) }}{% endif %}{% endmacro %}{{ m(40,s) }}"
        check(f"{what}: refused", rendered(text).startswith("refused: ")
              and ("million" in rendered(text)
                   or "memory" in rendered(text)), rendered(text)[:200])
    lines = "{% set ns=namespace(t='') %}{% for i in range(900) %}" \
        "{% set ns.t = ns.t ~ 'line ' ~ i ~ '\n' %}{% endfor %}" \
        "{{ ns.t|length }}"
    check("a message made line by line: as before", rendered(lines)
          == str(sum(len(f"line {i}\n") for i in range(900))),
          rendered(lines)[:200])


def said(text):
    try:
        return engine.exports(text)
    except engine.TemplateError as e:
        return f"refused: {e}"


def run_exports_tests():
    """What a template hands back (a notification reads its topic and
    destinations from it), as Jinja's own program for the template has
    it: the same answer on every Jinja."""
    print(f"\nwhat a template sets, Jinja {jinja2.__version__}")
    for text, want in {
        "plain {{ job.name }}": set(),
        '{% set topic = "a" %}': {"topic"},
        '{%- set topic="a" -%}': {"topic"},
        "{% set topic %}a{% endset %}": {"topic"},
        "{% if job.name %}{% set send = false %}{% endif %}": {"send"},
        '{% set a, skip = 1, ["x"] %}': {"a", "skip"},
        "{% macro destinations() %}{% endmacro %}": {"destinations"},
        "{% set topic = 1 %}{% set topic = 2 %}{% set b = 3 %}":
            {"topic", "b"},
        # not handed back: a loop's, a macro's, a namespace's, a quoted one
        "{% for topic in [1] %}{% set send = 1 %}{% endfor %}": set(),
        "{% macro m() %}{% set topic = 1 %}{% endmacro %}": {"m"},
        "{% set ns = namespace(topic=1) %}{% set ns.topic = 2 %}": {"ns"},
        '{{ "{% set topic = 1 %}" }}{# {% set topic = 1 %} #}': set(),
        "{% raw %}{% set topic = 1 %}{% endraw %}": set(),
        "{% set o %}{% set topic = 1 %}{% endset %}": {"o"},
        "{% with %}{% set topic = 1 %}{% endwith %}": set(),
        "{{ job.topic }}{{ job.exported_vars }}{{ exported_vars }}": set(),
    }.items():
        got = said(text)
        check(f"sets {sorted(want)}: {text}", got == want, got)
        # ...and it is what a run hands back
        try:
            ran = set(engine.render_vars(text, {"job": {"name": "c"}})[1])
        except engine.TemplateError as e:
            ran = f"refused: {e}"
        check("...as a run has it", ran == want, ran)
    for text in ("{% set topic = %}", "{% s\x01et topic = 1 %}",
                 "{% if %}", "{{ ", "{% endset %}"):
        check(f"can't be read, so no answer: {text!r}",
              str(said(text)).startswith("refused:"), said(text))
    # Jinja's program written another way than known here: no guess
    real = engine.ENV.compile
    for line in ("context.exported_vars |= {'topic'}",
                 "context.exported_vars.add(name)",
                 "e = context.exported_vars",
                 "context.exported_vars.update(names())",
                 "exported_vars = 1"):
        engine.ENV.compile = lambda *a, **k: (
            "def root(context):\n    name = 'topic'\n    " + line)
        try:
            got = said("x")
        finally:
            engine.ENV.compile = real
        check(f"not known, so refused: {line}",
              str(got).startswith("refused:"), got)
    for text, want in {
        '{% set topic = "a" %}Hi': "Hi",
        '{% if a %}{% set topic = "a" %}{% endif %}Hi':
            "{% if a %}{% endif %}Hi",
        "{% macro skip() %}{% endmacro %}": "refused",
    }.items():
        try:
            got = engine.without_sets(text, ("topic", "skip"))[0]
        except engine.TemplateError:
            got = "refused"
        check(f"taken out of {text}", got == want, got)


def run_nested_tests():
    """A template nested as deep as Save still takes, asked about from
    further down the stack (a notification being sent): what reads its
    values gave Python's own RecursionError, which nothing that sends
    takes for a template's mistake."""
    from pushraker import values

    def nested(n):
        return "{{ " + "(" * n + "job.x" + ")" * n + " > 1 }}"

    def deeper(k, f):
        return f() if k <= 0 else deeper(k - 1, f)
    most = max(n for n in range(20, 80) if engine.check(nested(n)) is None)
    text = nested(most)
    for name, ask, want in (
            ("chains", lambda: engine.chains(text), []),
            ("printer_needs", lambda: engine.printer_needs(text), {}),
            ("holds", lambda: engine.holds(
                text[:-2] + "for 3 minutes }}"), []),
            ("open_ended", lambda: engine.open_ended(text, "job", ["x"]),
             True),
            ("values.referenced", lambda: values.referenced([text]), [])):
        engine._chains.cache_clear()
        engine._holds.cache_clear()
        engine._open_ended.cache_clear()
        try:
            got = deeper(80, ask)
        except RecursionError:
            got = "RecursionError"
        check(f"nested {most} deep, from further down: {name}",
              got == want, got)
    engine._chains.cache_clear()
    check("...and not kept: read again from where it can be",
          engine.chains(text) == [("job", ["x"])], engine.chains(text))


def main():
    run_sandbox_tests()
    run_exports_tests()
    run_memory_tests()
    run_nested_tests()
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
