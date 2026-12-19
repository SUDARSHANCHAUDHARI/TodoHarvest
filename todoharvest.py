#!/usr/bin/env python3
"""TodoHarvest: collect every TODO/FIXME/HACK/XXX across many repos into one list.

Standard library only.
"""

import argparse
import datetime
import json
import os
import re
import stat
import unicodedata
import subprocess
import sys

TAGS = ("TODO", "FIXME", "HACK", "XXX")
SKIP_DIRS = {
    ".git", "node_modules", "target", "build", ".build", "dist", "__pycache__", ".venv", "venv",
    ".tox", ".next", ".gradle", ".idea", "Pods", "DerivedData", "site-packages", ".pnpm-store",
    ".mypy_cache", ".pytest_cache", ".ruff_cache",
}
__version__ = "1.0.0"
DEFAULT_MAX_SIZE = 1024 * 1024
TAG_RE = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b(?:\(([^)]*)\))?(?=[:\s]|$)[:\s-]*(.*)$")


_MD_META = re.compile(r"([\\`|<>*_\[\]])")


def _escape_char(ch):
    o = ord(ch)
    if o < 0x100:
        return "\\x%02x" % o
    return "\\u%04x" % o if o < 0x10000 else "\\U%08x" % o


def clean(value, keep=""):
    """Escape control, bidi, zero-width and line-separator characters.

    Untrusted text must not be able to rewrite the terminal or hide content.
    Characters listed in `keep` are left alone.
    """
    out = []
    for ch in str(value):
        o = ord(ch)
        bad = o < 0x20 or 0x7F <= o <= 0x9F or o in (0x2028, 0x2029) or unicodedata.category(ch) == "Cf"
        out.append(_escape_char(ch) if bad and ch not in keep else ch)
    return "".join(out)


def md(value):
    """Clean a value and escape Markdown metacharacters."""
    return _MD_META.sub(r"\\\1", clean(value))


def looks_binary(data):
    return b"\0" in data[:8192]


def read_regular_file(path, max_size):
    """Return the bytes of a regular file, or None for anything else.

    FIFOs, devices, sockets and symlinks are skipped so a hostile tree cannot hang the scan.
    """
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > max_size:
            return None
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb", closefd=False) as fh:
            return fh.read(max_size + 1)
    except OSError:
        return None
    finally:
        os.close(fd)


def skipped_dir(dirpath, name, skip):
    """True for a folder to leave out: a skip-list name, .git, or any Python virtualenv (it holds pyvenv.cfg)."""
    return name in skip or name == ".git" or os.path.isfile(os.path.join(dirpath, name, "pyvenv.cfg"))


def find_repos(root, skip):
    """Yield (repo name, repo dir) for each git repo under root.

    If root has no repos inside it, root itself is treated as one repo.
    """
    root = os.path.abspath(root)
    repos = []
    for dirpath, dirnames, _ in os.walk(root):
        if ".git" in dirnames or os.path.isfile(os.path.join(dirpath, ".git")):
            repos.append(dirpath)
        dirnames[:] = [d for d in dirnames if not skipped_dir(dirpath, d, skip)]
    if not repos:
        repos = [root]
    return sorted(repos)


def repo_label(root, repo):
    rel = os.path.relpath(repo, os.path.abspath(root))
    return os.path.basename(os.path.abspath(root)) if rel == "." else rel


def scan_repo(repo, skip, max_size, tags):
    """Return a list of hits for one repo. Nested repos are left to their own scan."""
    hits = []
    for dirpath, dirnames, filenames in os.walk(repo):
        keep = []
        for d in dirnames:
            if skipped_dir(dirpath, d, skip):
                continue
            full = os.path.join(dirpath, d)
            if os.path.exists(os.path.join(full, ".git")):
                continue
            keep.append(d)
        dirnames[:] = sorted(keep)
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            data = read_regular_file(path, max_size)
            if data is None or len(data) > max_size or looks_binary(data):
                continue
            relpath = os.path.relpath(path, repo).replace(os.sep, "/")
            for lineno, raw in enumerate(data.split(b"\n"), 1):
                line = raw.decode("utf-8", "replace")
                m = TAG_RE.search(line)
                if m and m.group(1) in tags:
                    hits.append({
                        "path": relpath,
                        "line": lineno,
                        "tag": m.group(1),
                        "owner": m.group(2) or None,
                        "text": m.group(3).strip().rstrip("*/-> ").strip(),
                        "_raw": line.rstrip("\r"),
                    })
    return hits


BLAME_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_ATTR_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
    "GIT_NO_LAZY_FETCH": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
    # An unmatchable allow-list overrides every protocol.* setting the repo might carry.
    "GIT_ALLOW_PROTOCOL": "none",
}
NO_PROTOCOLS = [
    arg for name in ("ext", "file", "ssh", "http", "https", "git")
    for arg in ("-c", "protocol.%s.allow=never" % name)
]


def blame_command(repo, relpath):
    """Blame the committed object (HEAD) so no working-tree filter, hook or textconv can run,
    and with every transport off so a missing object can never trigger a fetch."""
    return [
        "git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "diff.external=",
        "-c", "core.attributesFile=/dev/null", "-c", "protocol.allow=never", "-c", "protocol.file.allow=never",
        "-c", "core.sshCommand=false", *NO_PROTOCOLS, "--no-optional-locks",
        "-C", repo, "blame", "--porcelain", "--no-textconv",
        "HEAD", "--", relpath,
    ]


def blame_allowed(repo):
    """Blame only plain repos: .git must be a real folder, and its config must not declare a
    partial clone or promisor remote (those can fetch, and run remote helpers, on demand).
    The config is read as text so no git process starts here."""
    gitdir = os.path.join(repo, ".git")
    if os.path.islink(gitdir) or not os.path.isdir(gitdir):
        return False
    # commondir and config.worktree point git at config this check would not see.
    if any(os.path.lexists(os.path.join(gitdir, n)) for n in ("commondir", "config.worktree")):
        return False
    try:
        with open(os.path.join(gitdir, "config"), encoding="utf-8", errors="replace") as fh:
            config = fh.read().lower()
    except OSError:
        return False
    # Fail closed: any include, worktree config, partial clone or promisor setting means no blame.
    return not any(k in config for k in ("include", "worktreeconfig", "partialclone", "promisor"))


def blame_file(repo, relpath):
    """Return {line number: (author, iso date, line text)} from git blame HEAD, or {}."""
    if not blame_allowed(repo):
        return {}
    proc = subprocess.run(
        blame_command(repo, relpath), capture_output=True, text=True, errors="replace",
        env=dict(os.environ, **BLAME_ENV),
    )
    if proc.returncode != 0:
        return {}
    commits = {}
    result = {}
    current = None
    for line in proc.stdout.split("\n"):
        m = re.match(r"^([0-9a-f]{40}) \d+ (\d+)", line)
        if m:
            current = (m.group(1), int(m.group(2)))
            commits.setdefault(current[0], {})
            continue
        if line.startswith("\t"):
            if current:
                info = commits[current[0]]
                stamp = info.get("author-time")
                date = (
                    datetime.datetime.fromtimestamp(int(stamp), datetime.timezone.utc).strftime("%Y-%m-%d")
                    if stamp else None
                )
                result[current[1]] = (info.get("author", "unknown"), date, line[1:].rstrip("\r"))
            continue
        if current and " " in line:
            key, value = line.split(" ", 1)
            if key in ("author", "author-time"):
                commits[current[0]][key] = value
    return result


def add_blame(repo, hits):
    by_file = {}
    for h in hits:
        by_file.setdefault(h["path"], []).append(h)
    for path, items in by_file.items():
        info = blame_file(repo, path)
        for h in items:
            entry = info.get(h["line"])
            if entry is None:
                h["author"], h["date"] = None, None
            elif entry[2].strip() != h["_raw"].strip():
                h["author"], h["date"] = "uncommitted", None
            else:
                h["author"], h["date"] = entry[0], entry[1]


def harvest(roots, tags=TAGS, repo_filter=None, skip=SKIP_DIRS, max_size=DEFAULT_MAX_SIZE, blame=False):
    results = []
    seen = set()
    for root in roots:
        for repo in find_repos(root, skip):
            if repo in seen:
                continue
            seen.add(repo)
            label = repo_label(root, repo)
            if repo_filter and not any(f.lower() in label.lower() for f in repo_filter):
                continue
            hits = scan_repo(repo, skip, max_size, tags)
            if blame and hits:
                add_blame(repo, hits)
            for h in hits:
                h.pop("_raw", None)
                h["repo"] = label
                results.append(h)
    results.sort(key=lambda h: (h["repo"], h["path"], h["line"]))
    return results


def summary(items):
    counts = {}
    for h in items:
        counts[h["tag"]] = counts.get(h["tag"], 0) + 1
    return counts


def _who(h):
    bits = []
    if h.get("owner"):
        bits.append("@" + clean(h["owner"]))
    if h.get("author"):
        bits.append(("%s %s" % (clean(h["author"]), clean(h["date"] or ""))).strip())
    return ", ".join(bits)


def md_who(h):
    bits = []
    if h.get("owner"):
        bits.append("@" + md(h["owner"]))
    if h.get("author"):
        bits.append(("%s %s" % (md(h["author"]), md(h["date"] or ""))).strip())
    return ", ".join(bits)


def render_text(items):
    lines = []
    for h in items:
        who = _who(h)
        lines.append("%s/%s:%d: [%s] %s%s" % (clean(h["repo"]), clean(h["path"]), h["line"], h["tag"], clean(h["text"]), "  (%s)" % who if who else ""))
    counts = summary(items)
    repos = len({h["repo"] for h in items})
    tail = ", ".join("%d %s" % (counts[t], t) for t in TAGS if t in counts) or "none"
    lines.append("")
    lines.append("%d item%s across %d repo%s (%s)" % (len(items), "" if len(items) == 1 else "s", repos, "" if repos == 1 else "s", tail))
    return "\n".join(lines) + "\n"


def render_markdown(items):
    if not items:
        return "# TODO harvest\n\nNothing found.\n"
    lines = ["# TODO harvest", ""]
    counts = summary(items)
    lines.append("%d item%s: %s" % (len(items), "" if len(items) == 1 else "s", ", ".join("%d %s" % (counts[t], t) for t in TAGS if t in counts)))
    current = None
    for h in items:
        if h["repo"] != current:
            current = h["repo"]
            lines += ["", "## " + md(current), ""]
        who = _who(h)
        text = md(h["text"]) or "(no text)"
        lines.append("- [ ] **%s** %s:%d %s%s" % (h["tag"], md(h["path"]), h["line"], text, " _(%s)_" % md_who(h) if who else ""))
    return "\n".join(lines) + "\n"


def render_json(items):
    return json.dumps({"total": len(items), "by_tag": summary(items), "items": items}, indent=2) + "\n"


RENDERERS = {"text": render_text, "markdown": render_markdown, "json": render_json}


def parse_args(argv):
    p = argparse.ArgumentParser(
        prog="todoharvest",
        description="Collect TODO/FIXME/HACK/XXX comments across many repos into one list.",
    )
    p.add_argument("roots", nargs="*", default=["."], help="folders to scan (default: current directory)")
    p.add_argument("-f", "--format", choices=sorted(RENDERERS), default="text")
    p.add_argument("-t", "--tag", action="append", help="only this tag (repeat or comma-separate)")
    p.add_argument("-r", "--repo", action="append", help="only repos whose name contains this (repeatable)")
    p.add_argument("--blame", action="store_true", help="add author and date from git blame (slower)")
    p.add_argument("--exclude", action="append", default=[], help="extra directory name to skip (repeatable)")
    p.add_argument("--max-size", type=int, default=DEFAULT_MAX_SIZE, help="skip files larger than this many bytes")
    p.add_argument("--version", action="version", version="todoharvest " + __version__)
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    tags = TAGS
    if args.tag:
        wanted = {t.strip().upper() for chunk in args.tag for t in chunk.split(",") if t.strip()}
        bad = wanted - set(TAGS)
        if bad:
            print("todoharvest: unknown tag %s (use %s)" % (", ".join(sorted(bad)), ", ".join(TAGS)), file=sys.stderr)
            return 2
        tags = tuple(t for t in TAGS if t in wanted)
    if args.max_size < 1:
        print("todoharvest: --max-size must be at least 1", file=sys.stderr)
        return 2
    for root in args.roots:
        if not os.path.isdir(root):
            print("todoharvest: not a folder: %s" % root, file=sys.stderr)
            return 1
    items = harvest(
        args.roots, tags=tags, repo_filter=args.repo, skip=SKIP_DIRS | set(args.exclude),
        max_size=args.max_size, blame=args.blame,
    )
    try:
        sys.stdout.write(RENDERERS[args.format](items))
        sys.stdout.flush()
    except BrokenPipeError:
        # The reader (head, less) went away. Stop quietly and keep Python from complaining at exit.
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except (OSError, ValueError):
            pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("todoharvest: interrupted", file=sys.stderr)
        sys.exit(130)
