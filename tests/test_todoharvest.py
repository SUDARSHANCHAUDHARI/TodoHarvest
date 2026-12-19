import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import todoharvest  # noqa: E402


def write(path, content, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode) as fh:
        fh.write(content)


class HarvestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        # two "repos" (a .git folder is enough for detection)
        for repo in ("alpha", "beta"):
            os.makedirs(os.path.join(self.root, repo, ".git"))
        write(os.path.join(self.root, "alpha", "src", "a.py"), "x = 1\n# TODO: write tests\n# FIXME(sam): broken on empty input\n")
        write(os.path.join(self.root, "alpha", "node_modules", "dep", "i.js"), "// TODO: ignored\n")
        write(os.path.join(self.root, "alpha", "target", "out.txt"), "TODO ignored\n")
        write(os.path.join(self.root, "alpha", "build", "out.txt"), "TODO ignored\n")
        write(os.path.join(self.root, "alpha", "blob.bin"), b"\0\1TODO binary", mode="wb")
        write(os.path.join(self.root, "beta", "main.rs"), "// HACK - temporary\n// XXX revisit\nlet todo = 1; // not a tag\n")
        write(os.path.join(self.root, "beta", ".git", "config"), "TODO in git dir\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_finds_all_tags_and_skips_noise(self):
        items = todoharvest.harvest([self.root])
        got = [(h["repo"], h["path"], h["line"], h["tag"]) for h in items]
        self.assertEqual(got, [
            ("alpha", "src/a.py", 2, "TODO"),
            ("alpha", "src/a.py", 3, "FIXME"),
            ("beta", "main.rs", 1, "HACK"),
            ("beta", "main.rs", 2, "XXX"),
        ])

    def test_text_and_owner(self):
        items = todoharvest.harvest([self.root])
        fixme = [h for h in items if h["tag"] == "FIXME"][0]
        self.assertEqual(fixme["owner"], "sam")
        self.assertEqual(fixme["text"], "broken on empty input")

    def test_tag_filter(self):
        items = todoharvest.harvest([self.root], tags=("FIXME", "HACK"))
        self.assertEqual({h["tag"] for h in items}, {"FIXME", "HACK"})

    def test_repo_filter(self):
        items = todoharvest.harvest([self.root], repo_filter=["bet"])
        self.assertEqual({h["repo"] for h in items}, {"beta"})

    def test_no_repos_scans_root_as_one(self):
        with tempfile.TemporaryDirectory() as plain:
            write(os.path.join(plain, "n.txt"), "TODO one\n")
            items = todoharvest.harvest([plain])
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["repo"], os.path.basename(plain))

    def test_nested_repo_scanned_once_under_own_name(self):
        os.makedirs(os.path.join(self.root, "alpha", "vendor", "inner", ".git"))
        write(os.path.join(self.root, "alpha", "vendor", "inner", "z.py"), "# TODO inner\n")
        items = todoharvest.harvest([self.root])
        inner = [h for h in items if h["text"] == "inner"]
        self.assertEqual(len(inner), 1)
        self.assertEqual(inner[0]["repo"], os.path.join("alpha", "vendor", "inner"))

    def test_max_size_skips_big_files(self):
        write(os.path.join(self.root, "beta", "big.txt"), "TODO big\n" + "x" * 2000)
        items = todoharvest.harvest([self.root], max_size=1000)
        self.assertFalse(any(h["path"] == "big.txt" for h in items))

    def test_extra_exclude(self):
        write(os.path.join(self.root, "beta", "legacy", "l.py"), "# TODO legacy\n")
        items = todoharvest.harvest([self.root], skip=todoharvest.SKIP_DIRS | {"legacy"})
        self.assertFalse(any(h["text"] == "legacy" for h in items))


class RenderTests(unittest.TestCase):
    ITEMS = [
        {"repo": "alpha", "path": "a.py", "line": 3, "tag": "TODO", "owner": "sam", "text": "fix | pipe",
         "author": "Dana", "date": "2026-01-02"},
        {"repo": "beta", "path": "b.py", "line": 9, "tag": "HACK", "owner": None, "text": ""},
    ]

    def test_text(self):
        out = todoharvest.render_text(self.ITEMS)
        self.assertIn("alpha/a.py:3: [TODO] fix | pipe  (@sam, Dana 2026-01-02)", out)
        self.assertIn("2 items across 2 repos (1 TODO, 1 HACK)", out)

    def test_markdown(self):
        out = todoharvest.render_markdown(self.ITEMS)
        self.assertIn("## alpha", out)
        self.assertIn("- [ ] **TODO** a.py:3 fix \\| pipe", out)
        self.assertIn("(no text)", out)

    def test_json(self):
        data = json.loads(todoharvest.render_json(self.ITEMS))
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["by_tag"], {"TODO": 1, "HACK": 1})

    def test_empty(self):
        self.assertIn("0 items across 0 repos (none)", todoharvest.render_text([]))
        self.assertIn("Nothing found", todoharvest.render_markdown([]))


class SanitizeTests(unittest.TestCase):
    EVIL = [{"repo": "r\x1b[2K", "path": "p\x07.py", "line": 1, "tag": "TODO", "owner": "o\x1b", "text": "a\x1b[31m <b>|`x`</b>",
             "author": "au\x9bthor", "date": "2026-01-01"}]

    def test_text_has_no_control_chars(self):
        out = todoharvest.render_text(self.EVIL)
        for ch in ("\x1b", "\x07", "\x9b"):
            self.assertNotIn(ch, out)
        self.assertIn("r\\x1b[2K/p\\x07.py:1", out)

    def test_markdown_escapes_metacharacters(self):
        out = todoharvest.render_markdown(self.EVIL)
        for ch in ("\x1b", "\x07", "\x9b"):
            self.assertNotIn(ch, out)
        self.assertNotIn("<b>", out)
        self.assertIn("\\<b\\>\\|\\`x\\`\\<", out)

    def test_blame_command_is_hardened(self):
        from unittest import mock
        with mock.patch("todoharvest.subprocess.run") as run, \
                mock.patch("todoharvest.blame_allowed", return_value=True):
            run.return_value = mock.Mock(returncode=1, stdout="")
            todoharvest.blame_file("/r", "f.py")
        cmd = run.call_args[0][0]
        for flag in ("core.fsmonitor=false", "core.hooksPath=/dev/null", "diff.external=", "--no-textconv"):
            self.assertIn(flag, cmd)


class UnicodeTests(unittest.TestCase):
    def test_bidi_and_zero_width_escaped(self):
        out = todoharvest.clean("a\u202eb\u200bc\u2028d\u2029e")
        self.assertEqual(out, "a\\u202eb\\u200bc\\u2028d\\u2029e")

    def test_rendered_output_has_no_format_chars(self):
        item = [{"repo": "r", "path": "p\u202e.py", "line": 1, "tag": "TODO", "owner": None, "text": "x\u200by"}]
        for out in (todoharvest.render_text(item), todoharvest.render_markdown(item)):
            self.assertNotIn("\u202e", out)
            self.assertNotIn("\u200b", out)


class FileTypeTests(unittest.TestCase):
    def test_fifo_is_skipped_not_hung(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "ok.py"), "# TODO real\n")
            os.mkfifo(os.path.join(d, "pipe.txt"))
            signal.alarm(15)
            try:
                items = todoharvest.harvest([d])
            finally:
                signal.alarm(0)
            self.assertEqual([h["path"] for h in items], ["ok.py"])

    def test_symlink_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "real.py"), "# TODO real\n")
            os.symlink(os.path.join(d, "real.py"), os.path.join(d, "link.py"))
            items = todoharvest.harvest([d])
            self.assertEqual([h["path"] for h in items], ["real.py"])

    def test_line_numbers_match_git_not_unicode_separators(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "a.py"), "x\u2028y\x0cz\n# TODO here\n")
            self.assertEqual(todoharvest.harvest([d])[0]["line"], 2)


GIT_ENV = dict(
    os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
    GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@example.test", GIT_COMMITTER_NAME="T", GIT_COMMITTER_EMAIL="t@example.test",
)


def git(repo, *args):
    subprocess.run(["git", "-C", repo] + list(args), check=True, capture_output=True, env=GIT_ENV)


class BlameTests(unittest.TestCase):
    def make_repo(self, d):
        git(d, "init", "-q", "-b", "main")
        write(os.path.join(d, "a.py"), "x = 1\n# TODO committed\n")
        git(d, "add", "a.py")
        git(d, "commit", "-q", "-m", "init", "--no-gpg-sign")

    def test_blame_reads_head_author(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_repo(d)
            items = todoharvest.harvest([d], blame=True)
            self.assertEqual(items[0]["author"], "T")
            self.assertNotIn("_raw", items[0])

    def test_uncommitted_change_is_reported_not_guessed(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_repo(d)
            write(os.path.join(d, "a.py"), "x = 1\n# TODO new text\n")
            self.assertEqual(todoharvest.harvest([d], blame=True)[0]["author"], "uncommitted")

    def test_untracked_file_has_no_author(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_repo(d)
            write(os.path.join(d, "b.py"), "# TODO untracked\n")
            item = [h for h in todoharvest.harvest([d], blame=True) if h["path"] == "b.py"][0]
            self.assertIsNone(item["author"])

    def test_clean_filter_is_not_run(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_repo(d)
            marker = os.path.join(d, "..", os.path.basename(d) + ".marker")
            write(os.path.join(d, ".gitattributes"), "* filter=evil\n")
            with open(os.path.join(d, ".git", "config"), "a") as fh:
                fh.write('[filter "evil"]\n\tclean = touch %s; cat\n' % marker)
            todoharvest.harvest([d], blame=True)
            self.assertFalse(os.path.exists(marker))

    def test_blame_env_and_command(self):
        cmd = todoharvest.blame_command("/r", "f.py")
        self.assertIn("HEAD", cmd)
        self.assertIn("core.attributesFile=/dev/null", cmd)
        self.assertEqual(todoharvest.BLAME_ENV["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(todoharvest.BLAME_ENV["GIT_ATTR_NOSYSTEM"], "1")
        self.assertEqual(todoharvest.BLAME_ENV["GIT_NO_LAZY_FETCH"], "1")
        for opt in ("protocol.allow=never", "protocol.file.allow=never", "core.sshCommand=false"):
            self.assertIn(opt, cmd)

    def test_partial_clone_is_not_blamed(self):
        for extra in ("[extensions]\n\tpartialClone = origin\n", '[remote "origin"]\n\tpromisor = true\n'):
            with tempfile.TemporaryDirectory() as d:
                self.make_repo(d)
                with open(os.path.join(d, ".git", "config"), "a") as fh:
                    fh.write(extra)
                self.assertFalse(todoharvest.blame_allowed(d))
                self.assertIsNone(todoharvest.harvest([d], blame=True)[0]["author"])

    def test_config_redirects_are_not_blamed(self):
        for extra in ("[include]\n\tpath = /tmp/x\n", '[includeIf "gitdir:/"]\n\tpath = x\n',
                      "[extensions]\n\tworktreeConfig = true\n"):
            with tempfile.TemporaryDirectory() as d:
                self.make_repo(d)
                with open(os.path.join(d, ".git", "config"), "a") as fh:
                    fh.write(extra)
                self.assertFalse(todoharvest.blame_allowed(d))
        for name in ("commondir", "config.worktree"):
            with tempfile.TemporaryDirectory() as d:
                self.make_repo(d)
                write(os.path.join(d, ".git", name), "x\n")
                self.assertFalse(todoharvest.blame_allowed(d))

    def test_every_protocol_is_blocked(self):
        cmd = todoharvest.blame_command("/r", "f.py")
        for name in ("ext", "file", "ssh", "http", "https", "git"):
            self.assertIn("protocol.%s.allow=never" % name, cmd)
        self.assertEqual(todoharvest.BLAME_ENV["GIT_ALLOW_PROTOCOL"], "none")
        self.assertEqual(todoharvest.BLAME_ENV["GIT_CONFIG_GLOBAL"], "/dev/null")

    def test_gitdir_file_is_not_blamed(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, ".git"), "gitdir: /elsewhere\n")
            self.assertFalse(todoharvest.blame_allowed(d))


class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = todoharvest.main(list(argv))
        return code, buf.getvalue()

    def test_missing_root(self):
        self.assertEqual(todoharvest.main(["/nonexistent/folder"]), 1)

    def test_bad_tag(self):
        self.assertEqual(todoharvest.main(["--tag", "NOPE", "."]), 2)

    def test_json_output(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "f.py"), "# todo lower is ignored\n# TODO real\n")
            code, out = self.run_cli(d, "-f", "json", "-t", "todo")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["total"], 1)

    def test_max_size_must_be_positive(self):
        self.assertEqual(todoharvest.main(["--max-size", "0", "."]), 2)
        self.assertEqual(todoharvest.main(["--max-size", "-5", "."]), 2)

    def test_version_flag(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as cm:
            todoharvest.main(["--version"])
        self.assertEqual(cm.exception.code, 0)
        self.assertIn(todoharvest.__version__, out.getvalue())

    def test_broken_pipe_is_quiet(self):
        class Closed(io.StringIO):
            def write(self, s):
                raise BrokenPipeError()

        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "f.py"), "# TODO real\n")
            real = sys.stdout
            sys.stdout = Closed()
            try:
                with mock.patch("os.dup2"):
                    code = todoharvest.main([d])
            finally:
                sys.stdout = real
        self.assertEqual(code, 0)


class VenvAndPlaceholderTests(unittest.TestCase):
    def test_virtualenv_with_any_name_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".git"))
            write(os.path.join(d, "envs", "tools-env", "pyvenv.cfg"), "home = /usr/bin\n")
            write(os.path.join(d, "envs", "tools-env", "lib", "python3", "site-packages", "x.py"), "# TODO vendor\n")
            write(os.path.join(d, "app.py"), "# TODO mine\n")
            items = todoharvest.harvest([d])
        self.assertEqual([h["path"] for h in items], ["app.py"])

    def test_package_stores_are_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".git"))
            write(os.path.join(d, ".pnpm-store", "v3", "f"), "TODO store\n")
            write(os.path.join(d, "lib", "site-packages", "y.py"), "# TODO vendor\n")
            write(os.path.join(d, "app.py"), "# TODO mine\n")
            items = todoharvest.harvest([d])
        self.assertEqual([h["path"] for h in items], ["app.py"])

    def test_placeholders_are_not_tags(self):
        for line in ("XXX/YYY/ZZZ", '"XXX",', "call(XXX)", "XXX-XXX-XXXX", "TODO(a)b"):
            self.assertIsNone(todoharvest.TAG_RE.search(line), line)
        for line in ("// TODO fix", "# FIXME: x", "TODO(sam): y", "<!-- HACK - hmm -->", "XXX"):
            self.assertIsNotNone(todoharvest.TAG_RE.search(line), line)


if __name__ == "__main__":
    unittest.main()
