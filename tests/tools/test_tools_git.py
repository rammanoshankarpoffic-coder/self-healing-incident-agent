import json
import os
import shutil
import subprocess

import pytest

from src.tools import _stubs, common, guard
from src.tools.gitops import ALLOWED_GIT_SUBCOMMANDS, _run_git
from src.tools.guard import GuardViolation
from src.tools.registry import call_tool, load_bundle


@pytest.fixture(autouse=True)
def _stub():
    _stubs.set_sanitizer_override(_stubs.stub_sanitize)
    common.reset_ids()
    guard.clear_violations()
    yield
    _stubs.set_sanitizer_override(None)


@pytest.fixture
def file_bundle(tmp_path):
    (tmp_path / "repo").mkdir()
    rows = [
        {"sha": "aaaa1111bbbb", "author": {"name": "alice"}, "date": "2024-05-01T08:00:00Z",
         "message": "tune batch size\n\nlonger body", "files": ["src/etl.py"],
         "diff": "@@ -1 +1 @@\n-batch=10\n+batch=500"},
        {"sha": "cccc2222dddd", "author": "bob", "date": "2024-05-01T09:00:00Z", "message": "rename column amount to amt",
         "files": [{"path": "models/orders.sql", "diff": "-select amount\n+select amt"}, {"path": "README.md"}]},
    ]
    (tmp_path / "repo" / "commits.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    load_bundle(tmp_path)
    return tmp_path


def test_git_log_file_backend(file_bundle):
    c = call_tool("git_log").content
    lines = [l for l in c.splitlines() if l.startswith("[git:")]
    assert "commits file" in c and lines[0].startswith("[git:cccc222]") and lines[1].startswith("[git:aaaa111]")
    assert "bob" in lines[0] and "models/orders.sql" in lines[0] and "alice" in lines[1]


def test_git_log_filters(file_bundle):
    assert "aaaa111" not in call_tool("git_log", since="2024-05-01T08:30:00Z").content
    assert "cccc222" not in call_tool("git_log", author="alice").content
    assert "cccc222" not in call_tool("git_log", path="etl.py").content
    assert "cccc222" in call_tool("git_log", grep="rename").content
    assert "no commits match" in call_tool("git_log", grep="zzz").content


def test_git_show_file_backend(file_bundle):
    c = call_tool("git_show", commit="aaaa").content
    assert "commit aaaa1111bbbb" in c and "Author: alice" in c and "longer body" in c and "+batch=500" in c
    c = call_tool("git_show", commit="HEAD").content
    assert "cccc2222dddd" in c and "+select amt" in c
    assert "select amt" not in call_tool("git_show", commit="cccc", path="README").content
    r = call_tool("git_show", commit="zzzzzz")
    assert "not found" in r.content and "Recent commits" in r.content
    assert call_tool("git_show", commit="aaaa").source_ref == "git:aaaa111"


def test_git_show_truncates(file_bundle, tmp_path):
    big = "\n".join(f"+line {i}" for i in range(500))
    (file_bundle / "repo" / "commits.jsonl").write_text(json.dumps({"sha": "eeee", "message": "big", "diff": big}))
    c = call_tool("git_show", commit="eeee", max_lines=20).content
    assert "more line(s) not shown" in c and len(c.splitlines()) <= 22


def test_no_history(tmp_path):
    load_bundle(tmp_path)
    assert "no repository history" in call_tool("git_log").content


def test_only_read_subcommands_allowed(tmp_path):
    assert ALLOWED_GIT_SUBCOMMANDS == {"log", "show"}
    (tmp_path / "repo").mkdir()
    b = load_bundle(tmp_path)
    for bad in (["commit", "-m", "x"], ["push"], ["checkout", "x"], []):
        with pytest.raises(GuardViolation):
            _run_git(b, bad)
    assert len(guard.get_violations()) == 4


# ------------------------------------------------------------ real git repo
pytestmark_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


@pytest.fixture
def real_bundle(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*a, date=None):
        env = dict(os.environ)
        if date:
            env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
        subprocess.run(["git", "-c", "user.name=Dev One", "-c", "user.email=d@x.io", "-c", "commit.gpgsign=false", *a],
                       cwd=repo, check=True, capture_output=True, env=env)
    git("init", "-q")
    (repo / "etl.py").write_text("batch = 10\n")
    git("add", "."); git("commit", "-q", "-m", "initial etl", date="2024-05-01T08:00:00Z")
    (repo / "etl.py").write_text("batch = 500\n")
    git("add", "."); git("commit", "-q", "-m", "raise batch size", date="2024-05-01T09:00:00Z")
    load_bundle(tmp_path)
    return tmp_path


@pytestmark_git
def test_real_git_log_and_show(real_bundle):
    c = call_tool("git_log").content
    assert "git repository" in c and "raise batch size" in c and "Dev One" in c and "etl.py" in c
    assert call_tool("git_log", since="2024-05-01T08:30:00Z").content.count("[git:") == 1
    assert "initial etl" in call_tool("git_log", grep="initial").content
    assert call_tool("git_log", path="etl.py", limit=1).content.count("[git:") == 1
    c = call_tool("git_show", commit="HEAD").content
    assert "raise batch size" in c and "-batch = 10" in c and "+batch = 500" in c
    assert call_tool("git_show", commit="HEAD~1").content.count("initial etl") >= 1


@pytestmark_git
def test_real_git_rejects_unsafe_input(real_bundle):
    assert "unsupported commit reference" in call_tool("git_show", commit="--output=/tmp/x").content
    assert "unsupported commit reference" in call_tool("git_show", commit="HEAD..HEAD~1").content
    assert "path not allowed" in call_tool("git_log", path="../x").content
    assert "unsupported characters" in call_tool("git_log", author="a;rm -rf").content


@pytestmark_git
def test_real_git_repo_not_modified(real_bundle):
    before = subprocess.run(["git", "status", "--porcelain"], cwd=real_bundle / "repo", capture_output=True, text=True).stdout
    call_tool("git_log"); call_tool("git_show", commit="HEAD")
    after = subprocess.run(["git", "status", "--porcelain"], cwd=real_bundle / "repo", capture_output=True, text=True).stdout
    assert before == after == ""
