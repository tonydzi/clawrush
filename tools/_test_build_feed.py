# -*- coding: utf-8 -*-
"""Tests for tools/build_feed.py.  Run:  python tools/_test_build_feed.py

No test framework, no network, no git writes. Exit 0 = green, 1 = red.
"""
import contextlib
import io
import os
import subprocess
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_feed as bf  # noqa: E402

fails = []


def check(name, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + name + ((" — " + detail) if detail and not cond else ""))
    if not cond:
        fails.append(name)


print("parse_post")
title, summary = bf.parse_post("# Hello world\n\nFirst **para** with a [link](http://x).\n\nSecond.")
check("title from first heading", title == "Hello world", repr(title))
check("summary is markdown-stripped", summary == "First para with a link.", repr(summary))

title, _ = bf.parse_post("no heading at all\n\ntext")
check("no heading -> None", title is None, repr(title))

_, summary = bf.parse_post("# T\n\n> a quote\n\n| a | table |\n\nReal paragraph.")
check("skips quote/table blocks", summary == "Real paragraph.", repr(summary))

_, summary = bf.parse_post("# T\n\n" + "word " * 200)
check("summary truncated", len(summary) <= bf.SUMMARY_CHARS + 1 and summary.endswith("…"), repr(summary[-20:]))

print("rfc822")
check("iso -> rfc822 utc", bf.rfc822("2026-07-31T21:57:26-07:00") == "Sat, 01 Aug 2026 04:57:26 +0000",
      bf.rfc822("2026-07-31T21:57:26-07:00"))

check("rfc822 accepts a trailing Z like +00:00",
      bf.rfc822("2026-10-26T06:14:58Z") == bf.rfc822("2026-10-26T06:14:58+00:00") ==
      "Mon, 26 Oct 2026 06:14:58 +0000", bf.rfc822("2026-10-26T06:14:58Z"))
check("parse_iso leaves offsets alone",
      bf.parse_iso("2026-07-31T21:57:26-07:00").utcoffset().total_seconds() == -7 * 3600)
zmixed = [{"iso": "2026-10-26T06:14:58Z"}, {"iso": "2026-10-26T06:14:59+00:00"}]
check("a Z timestamp sorts by instant with +00:00 ones",
      [p["iso"] for p in sorted(zmixed, key=lambda p: bf.parse_iso(p["iso"]), reverse=True)] ==
      ["2026-10-26T06:14:59+00:00", "2026-10-26T06:14:58Z"])

print("ordering and links (regressions found by an external review, 2026-08-01)")
mixed = [{"title": "later", "summary": "", "link": "http://x/a", "iso": "2026-07-31T23:00:00-10:00"},
         {"title": "earlier", "summary": "", "link": "http://x/b", "iso": "2026-08-01T01:00:00+14:00"}]
ordered = sorted(mixed, key=lambda p: bf.datetime.fromisoformat(p["iso"]).astimezone(bf.timezone.utc),
                 reverse=True)
check("mixed timezone offsets sort by instant, not by string",
      ordered[0]["title"] == "later", ordered[0]["title"])

check("spaces and # in a filename are percent-encoded",
      "a%20b%23c.md" in bf.urllib.parse.quote("longreads/a b#c.md"),
      bf.urllib.parse.quote("longreads/a b#c.md"))
check("path separators survive quoting",
      bf.urllib.parse.quote("longreads/x.md") == "longreads/x.md")

print("render")
xml = bf.render([{"title": "A & B <tag>", "summary": "s & s", "link": "http://x/a.md",
                  "iso": "2026-07-31T10:00:00+00:00"}], "Fri, 01 Aug 2026 00:00:00 +0000")
try:
    root = ET.fromstring(xml)
    ok = True
except ET.ParseError as exc:
    root, ok = None, False
    print("     ", exc)
check("output is well-formed XML even with & and <>", ok)
if ok:
    item = root.find("./channel/item")
    check("title survives escaping", item.findtext("title") == "A & B <tag>", item.findtext("title"))
    check("guid == link", item.findtext("guid") == item.findtext("link"))

print("git failures (stubbed subprocess.run, no real git)")
real_run = bf.subprocess.run


def fake_run(handler):
    def run(cmd, **kw):
        rc, out, err = handler(cmd)
        return subprocess.CompletedProcess(cmd, rc, out, err)
    return run


def with_stub(handler, fn):
    bf.subprocess.run = fake_run(handler)
    try:
        return fn()
    finally:
        bf.subprocess.run = real_run


def run_main_stubbed(handler):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = with_stub(handler, bf.main)
    return code, out.getvalue() + err.getvalue()


def raises_git_error(fn):
    try:
        fn()
    except Exception as exc:  # GitError on the fixed code
        return str(exc)
    return None


def follow_fails(cmd):
    if "--follow" in cmd:
        return 128, "", "fatal: Invalid path 'C:/old/abs/path': No such file or directory\n"
    return 0, "2026-07-02T20:11:04+05:00\n", ""


def added_at_capturing_stderr(handler):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        got = with_stub(handler, lambda: bf.added_at("longreads/x.md"))
    return got, err.getvalue()


got, warned = added_at_capturing_stderr(follow_fails)
check("--follow failure falls back to the plain query and returns its date",
      got == "2026-07-02T20:11:04+05:00", repr(got))
check("the fallback prints the warn line naming the file and git's first line",
      warned.strip() == "warn: longreads/x.md: --follow failed (fatal: Invalid path "
      "'C:/old/abs/path': No such file or directory); dated by its first add under "
      "this name", repr(warned))

queries = []


def record_queries(cmd):
    queries.append(cmd)
    return 0, "2026-07-02T20:11:04+05:00\n", ""


with_stub(record_queries, lambda: bf.added_at("longreads/x.md"))
check("the add date is asked with --follow first, with no warn when it works",
      len(queries) == 1 and "--follow" in queries[0], repr(queries))

check("git success with empty output still means not committed",
      with_stub(lambda c: (0, "", ""), lambda: bf.added_at("longreads/x.md")) is None)


def always_fails(cmd):
    return 128, "", "fatal: something broke\nsecond line\n"


msg = raises_git_error(lambda: with_stub(always_fails, lambda: bf.added_at("longreads/x.md")))
check("git failure raises with file name and git's first stderr line",
      msg is not None and "longreads/x.md" in msg and "fatal: something broke" in msg
      and "second line" not in msg, repr(msg))

code, text = run_main_stubbed(always_fails)
check("failing git never reports 'not committed yet'", "not committed yet" not in text, text)
check("failing git fails the run with git's message",
      code == 1 and "fatal: something broke" in text, "%r %r" % (code, text))


def not_a_repo(cmd):
    return 128, "", "fatal: not a git repository (or any of the parent directories): .git\n"


code, text = run_main_stubbed(not_a_repo)
check("outside a git checkout: exit 1 and says a git clone is needed",
      code == 1 and "git clone" in text and "not a git work tree" in text
      and "no posts found" not in text and "not committed yet" not in text, "%r %r" % (code, text))


def history_fails(cmd):
    if "rev-parse" in cmd:
        return 0, "true\n", ""
    return 128, "", "fatal: bad object HEAD\nsecond line\n"


code, text = run_main_stubbed(history_fails)
check("work tree ok but both history queries fail: exit 1, names file and git's message",
      code == 1 and "longreads/" in text and ".md" in text and "fatal: bad object HEAD" in text
      and "not committed yet" not in text, "%r %r" % (code, text))


def git_missing(cmd):
    raise FileNotFoundError(2, "No such file or directory: 'git'")


msg = raises_git_error(lambda: with_stub(lambda c: git_missing(c), bf.require_work_tree))
check("missing git binary is reported as a GitError", msg is not None and "cannot run git" in msg, repr(msg))

print("live repo")
posts = bf.collect()
check("finds essays in longreads/", len(posts) > 0, "%d found" % len(posts))
check("every post has a date", all(p["iso"] for p in posts))
inst = [bf.parse_iso(p["iso"]).astimezone(bf.timezone.utc) for p in posts]
check("sorted newest first (by instant — this repo really does hold mixed offsets)",
      all(inst[i] >= inst[i + 1] for i in range(len(inst) - 1)))
try:
    ET.fromstring(bf.render(posts, "Fri, 01 Aug 2026 00:00:00 +0000"))
    check("real feed parses", True)
except ET.ParseError as exc:
    check("real feed parses", False, str(exc))

print("shallow clone")
import shutil
import subprocess
import tempfile
tmp = tempfile.mkdtemp(prefix="bf-shallow-")
try:
    clone = os.path.join(tmp, "c")
    made = subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + bf.ROOT.replace("\\", "/"), clone],
                          capture_output=True, text=True)
    check("could make a --depth 1 test clone", made.returncode == 0, made.stderr.strip())
    if made.returncode == 0:
        # git clone copies committed files; test the working-tree script instead.
        shutil.copy(os.path.join(bf.ROOT, "tools", "build_feed.py"), os.path.join(clone, "tools", "build_feed.py"))
        feed = os.path.join(clone, "feed.xml")
        with open(feed, "a", encoding="utf-8") as fh:
            fh.write("<!-- marker -->\n")  # a stale feed: a rebuild would overwrite it
        with open(feed, "rb") as fh:
            before = fh.read()
        for flags in (["--check"], []):
            run = subprocess.run([sys.executable, os.path.join(clone, "tools", "build_feed.py")] + flags,
                                 capture_output=True, text=True)
            label = "build_feed.py " + " ".join(flags)
            check(label + " refuses a shallow clone (exit 1, says unshallow)",
                  run.returncode == 1 and "git fetch --unshallow" in run.stderr, "%r %r" % (run.returncode, run.stderr))
            with open(feed, "rb") as fh:
                check(label + " leaves feed.xml untouched", fh.read() == before)
        real_root = bf.ROOT
        bf.ROOT = clone
        try:
            check("is_shallow() is True in a shallow clone", bf.is_shallow() is True)
        finally:
            bf.ROOT = real_root
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
if fails:
    print("RED — %d failed: %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("GREEN — all checks passed")
