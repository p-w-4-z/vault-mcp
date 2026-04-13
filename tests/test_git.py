"""Tests for vault-mcp git integration.

All subprocess calls are mocked — no real git operations.
"""

from __future__ import annotations

import subprocess
from unittest.mock import MagicMock, call, patch

import pytest

from vault_mcp.git import (
    MAX_DIFF_CHARS,
    GitError,
    GitNotAvailable,
    NotAGitRepo,
    _run_git,
    _truncate_diff,
    _validate_path_within_vault,
    git_blame,
    git_commit,
    git_diff,
    git_history,
    git_log,
)


# --- Path validation ---


class TestValidatePathWithinVault:
    def test_simple_path(self, tmp_path):
        result = _validate_path_within_vault(str(tmp_path), "notes/hello.md")
        assert result == "notes/hello.md"

    def test_path_with_dots_within_vault(self, tmp_path):
        result = _validate_path_within_vault(str(tmp_path), "notes/../other/file.md")
        assert result == "other/file.md"

    def test_path_traversal_blocked(self, tmp_path):
        with pytest.raises(ValueError, match="escapes the vault root"):
            _validate_path_within_vault(str(tmp_path), "../../etc/passwd")

    def test_absolute_path_blocked(self, tmp_path):
        # On Linux, this resolves outside the vault
        with pytest.raises(ValueError, match="escapes the vault root"):
            _validate_path_within_vault(str(tmp_path), "/etc/passwd")

    def test_backslash_normalization(self, tmp_path):
        result = _validate_path_within_vault(str(tmp_path), "notes\\sub\\file.md")
        assert result == "notes/sub/file.md"

    def test_trailing_slash_stripped(self, tmp_path):
        result = _validate_path_within_vault(str(tmp_path), "notes/file.md/")
        assert result == "notes/file.md"

    def test_leading_slash_rejected(self, tmp_path):
        with pytest.raises(ValueError, match="escapes the vault root"):
            _validate_path_within_vault(str(tmp_path), "/notes/file.md")


# --- _run_git ---


class TestRunGit:
    @patch("vault_mcp.git.subprocess.run")
    def test_success(self, mock_run, tmp_path):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["git", "status"],
            returncode=0,
            stdout="clean",
            stderr="",
        )
        result = _run_git(str(tmp_path), ["status"])
        assert result.stdout == "clean"
        mock_run.assert_called_once_with(
            ["git", "status"],
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
            timeout=10,
        )

    @patch("vault_mcp.git.subprocess.run")
    def test_git_not_installed(self, mock_run, tmp_path):
        mock_run.side_effect = FileNotFoundError()
        with pytest.raises(GitNotAvailable, match="not installed"):
            _run_git(str(tmp_path), ["status"])

    @patch("vault_mcp.git.subprocess.run")
    def test_timeout(self, mock_run, tmp_path):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="git", timeout=10)
        with pytest.raises(GitError, match="timed out"):
            _run_git(str(tmp_path), ["status"])

    @patch("vault_mcp.git.subprocess.run")
    def test_not_a_git_repo(self, mock_run, tmp_path):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["git", "status"],
            returncode=128,
            stdout="",
            stderr="fatal: not a git repository",
        )
        with pytest.raises(NotAGitRepo, match="not a git repository"):
            _run_git(str(tmp_path), ["status"])

    @patch("vault_mcp.git.subprocess.run")
    def test_generic_error(self, mock_run, tmp_path):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["git", "foo"],
            returncode=1,
            stdout="",
            stderr="git: 'foo' is not a git command",
        )
        with pytest.raises(GitError, match="not a git command"):
            _run_git(str(tmp_path), ["foo"])

    @patch("vault_mcp.git.subprocess.run")
    def test_check_false_does_not_raise(self, mock_run, tmp_path):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["git", "diff"],
            returncode=1,
            stdout="some output",
            stderr="some warning",
        )
        result = _run_git(str(tmp_path), ["diff"], check=False)
        assert result.stdout == "some output"


# --- Truncation ---


class TestTruncateDiff:
    def test_short_text_unchanged(self):
        text = "small diff"
        assert _truncate_diff(text) == text

    def test_long_text_truncated(self):
        text = "x" * (MAX_DIFF_CHARS + 1000)
        result = _truncate_diff(text)
        assert len(result) < len(text)
        assert "[...truncated, 1000 more characters]" in result

    def test_exact_limit_unchanged(self):
        text = "x" * MAX_DIFF_CHARS
        assert _truncate_diff(text) == text


# --- git_log ---


class TestGitLog:
    @patch("vault_mcp.git._run_git")
    def test_returns_parsed_commits(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(
            stdout=(
                "abc123full\n"
                "abc123\n"
                "John Doe\n"
                "2026-04-13T10:00:00+02:00\n"
                "Initial commit\n"
                "---END---\n"
                "def456full\n"
                "def456\n"
                "Jane Doe\n"
                "2026-04-12T09:00:00+02:00\n"
                "Add notes\n"
                "---END---"
            )
        )
        result = git_log(str(tmp_path), limit=20)
        assert len(result) == 2
        assert result[0]["hash"] == "abc123full"
        assert result[0]["short_hash"] == "abc123"
        assert result[0]["author"] == "John Doe"
        assert result[0]["message"] == "Initial commit"
        assert result[1]["hash"] == "def456full"

    @patch("vault_mcp.git._run_git")
    def test_empty_log(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(stdout="")
        result = git_log(str(tmp_path))
        assert result == []

    @patch("vault_mcp.git._run_git")
    def test_file_path_passed_to_git(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(stdout="")
        git_log(str(tmp_path), path="notes/hello.md", limit=5)
        args = mock_run.call_args[0][1]
        assert "--" in args
        assert "notes/hello.md" in args
        assert "--max-count=5" in args

    @patch("vault_mcp.git._run_git")
    def test_path_traversal_blocked(self, mock_run, tmp_path):
        with pytest.raises(ValueError, match="escapes"):
            git_log(str(tmp_path), path="../../etc/passwd")


# --- git_diff ---


class TestGitDiff:
    @patch("vault_mcp.git._run_git")
    def test_returns_structured_diff(self, mock_run, tmp_path):
        def side_effect(vault_root, args, **kwargs):
            if args[:2] == ["diff", "HEAD"] and "--shortstat" not in args and "--stat" not in args:
                return MagicMock(
                    stdout="diff --git a/note.md b/note.md\n+new line\n",
                    returncode=0,
                    stderr="",
                )
            elif "--stat" in args:
                return MagicMock(
                    stdout=" note.md | 1 +\n 1 file changed",
                    returncode=0,
                    stderr="",
                )
            elif "--shortstat" in args:
                return MagicMock(
                    stdout=" 1 file changed, 1 insertion(+)",
                    returncode=0,
                    stderr="",
                )
            return MagicMock(stdout="", returncode=0, stderr="")

        mock_run.side_effect = side_effect
        result = git_diff(str(tmp_path))
        assert "diff --git" in result["diff"]
        assert result["files_changed"] == 1
        assert result["insertions"] == 1
        assert result["deletions"] == 0

    @patch("vault_mcp.git._run_git")
    def test_diff_with_path(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(
            stdout="", returncode=0, stderr=""
        )
        git_diff(str(tmp_path), path="notes/test.md")
        # Verify that the path is passed through to at least one call
        all_args = [c[0][1] for c in mock_run.call_args_list]
        path_found = any("notes/test.md" in a for a in all_args)
        assert path_found

    @patch("vault_mcp.git._run_git")
    def test_large_diff_truncated(self, mock_run, tmp_path):
        big_diff = "+" * (MAX_DIFF_CHARS + 5000)

        def side_effect(vault_root, args, **kwargs):
            if args[:2] == ["diff", "HEAD"] and "--shortstat" not in args and "--stat" not in args:
                return MagicMock(stdout=big_diff, returncode=0, stderr="")
            return MagicMock(stdout="", returncode=0, stderr="")

        mock_run.side_effect = side_effect
        result = git_diff(str(tmp_path))
        assert "[...truncated" in result["diff"]


# --- git_blame ---


class TestGitBlame:
    @patch("vault_mcp.git._is_binary_path", return_value=False)
    @patch("vault_mcp.git._run_git")
    def test_parses_porcelain_output(self, mock_run, mock_binary, tmp_path):
        porcelain = (
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa 1 1 1\n"
            "author John Doe\n"
            "author-mail <john@example.com>\n"
            "author-time 1712000000\n"
            "author-tz +0200\n"
            "committer John Doe\n"
            "committer-mail <john@example.com>\n"
            "committer-time 1712000000\n"
            "committer-tz +0200\n"
            "summary Initial commit\n"
            "filename notes/hello.md\n"
            "\tHello, world!\n"
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa 2 2\n"
            "\tSecond line\n"
        )
        mock_run.return_value = MagicMock(stdout=porcelain)
        result = git_blame(str(tmp_path), "notes/hello.md")
        assert len(result) == 2
        assert result[0]["line_number"] == 1
        assert result[0]["content"] == "Hello, world!"
        assert result[0]["author"] == "John Doe"
        assert result[0]["short_hash"] == "aaaaaaaa"
        assert result[1]["line_number"] == 2
        assert result[1]["content"] == "Second line"

    @patch("vault_mcp.git._is_binary_path", return_value=True)
    def test_binary_file_raises(self, mock_binary, tmp_path):
        with pytest.raises(GitError, match="binary file"):
            git_blame(str(tmp_path), "image.png")

    @patch("vault_mcp.git._is_binary_path", return_value=False)
    @patch("vault_mcp.git._run_git")
    def test_empty_blame(self, mock_run, mock_binary, tmp_path):
        mock_run.return_value = MagicMock(stdout="")
        result = git_blame(str(tmp_path), "empty.md")
        assert result == []

    def test_path_traversal_blocked(self, tmp_path):
        with pytest.raises(ValueError, match="escapes"):
            git_blame(str(tmp_path), "../../etc/passwd")


# --- git_history ---


class TestGitHistory:
    @patch("vault_mcp.git._run_git")
    @patch("vault_mcp.git.git_log")
    def test_returns_versions_with_diffs(self, mock_log, mock_run, tmp_path):
        mock_log.return_value = [
            {
                "hash": "abc123" * 7 + "ab",
                "short_hash": "abc123",
                "author": "John Doe",
                "date": "2026-04-13T10:00:00+02:00",
                "message": "Update note",
            },
        ]
        mock_run.return_value = MagicMock(
            stdout="+new line\n-old line\n",
            returncode=0,
        )
        result = git_history(str(tmp_path), "notes/hello.md", limit=5)
        assert len(result) == 1
        assert result[0]["message"] == "Update note"
        assert "+new line" in result[0]["diff"]

    @patch("vault_mcp.git._run_git")
    @patch("vault_mcp.git.git_log")
    def test_first_commit_shows_initial_content(self, mock_log, mock_run, tmp_path):
        mock_log.return_value = [
            {
                "hash": "aaa111" * 7 + "aa",
                "short_hash": "aaa111",
                "author": "John Doe",
                "date": "2026-04-12T09:00:00+02:00",
                "message": "Initial commit",
            },
        ]

        def side_effect(vault_root, args, **kwargs):
            if args[0] == "diff":
                return MagicMock(stdout="", returncode=1)
            elif args[0] == "show":
                return MagicMock(stdout="# Hello\n\nFirst version.", returncode=0)
            return MagicMock(stdout="", returncode=0)

        mock_run.side_effect = side_effect
        result = git_history(str(tmp_path), "notes/hello.md")
        assert len(result) == 1
        assert "[initial version]" in result[0]["diff"]
        assert "First version." in result[0]["diff"]


# --- git_commit ---


class TestGitCommit:
    @patch("vault_mcp.git._run_git")
    def test_commit_all_changes(self, mock_run, tmp_path):
        call_count = [0]

        def side_effect(vault_root, args, **kwargs):
            call_count[0] += 1
            if args == ["add", "-A"]:
                return MagicMock(stdout="", returncode=0)
            elif args == ["status", "--porcelain"]:
                return MagicMock(stdout="M notes/hello.md\n", returncode=0)
            elif args == ["diff", "--cached", "--name-only"]:
                return MagicMock(stdout="notes/hello.md\n", returncode=0)
            elif args[0] == "commit":
                return MagicMock(stdout="", returncode=0)
            elif args[0] == "log":
                return MagicMock(stdout="abc123full\nabc123\n", returncode=0)
            elif "--shortstat" in args:
                return MagicMock(stdout=" 1 file changed, 2 insertions(+)", returncode=0)
            elif "--stat" in args:
                return MagicMock(stdout=" notes/hello.md | 2 ++", returncode=0)
            return MagicMock(stdout="", returncode=0)

        mock_run.side_effect = side_effect
        result = git_commit(str(tmp_path), "Update notes")
        assert result["hash"] == "abc123full"
        assert result["message"] == "Update notes"
        assert result["files_changed"] == 1

    @patch("vault_mcp.git._run_git")
    def test_commit_specific_paths(self, mock_run, tmp_path):
        staged_paths = []

        def side_effect(vault_root, args, **kwargs):
            if args[0] == "add":
                staged_paths.extend(args[2:])  # skip "add" and "--"
                return MagicMock(stdout="", returncode=0)
            elif args == ["status", "--porcelain"]:
                return MagicMock(stdout="M notes/a.md\n", returncode=0)
            elif args == ["diff", "--cached", "--name-only"]:
                return MagicMock(stdout="notes/a.md\n", returncode=0)
            elif args[0] == "commit":
                return MagicMock(stdout="", returncode=0)
            elif args[0] == "log":
                return MagicMock(stdout="def456full\ndef456\n", returncode=0)
            return MagicMock(stdout="", returncode=0)

        mock_run.side_effect = side_effect
        result = git_commit(str(tmp_path), "Selective commit", paths=["notes/a.md"])
        assert "notes/a.md" in staged_paths

    @patch("vault_mcp.git._run_git")
    def test_nothing_to_commit(self, mock_run, tmp_path):
        def side_effect(vault_root, args, **kwargs):
            if args[0] == "add":
                return MagicMock(stdout="", returncode=0)
            elif args == ["status", "--porcelain"]:
                return MagicMock(stdout="", returncode=0)
            elif args == ["diff", "--cached", "--name-only"]:
                return MagicMock(stdout="", returncode=0)
            return MagicMock(stdout="", returncode=0)

        mock_run.side_effect = side_effect
        result = git_commit(str(tmp_path), "No changes")
        assert result["hash"] is None
        assert "Nothing to commit" in result["note"]

    def test_empty_message_raises(self, tmp_path):
        with pytest.raises(ValueError, match="empty"):
            git_commit(str(tmp_path), "")

    def test_whitespace_message_raises(self, tmp_path):
        with pytest.raises(ValueError, match="empty"):
            git_commit(str(tmp_path), "   ")

    @patch("vault_mcp.git._run_git")
    def test_path_traversal_in_commit_blocked(self, mock_run, tmp_path):
        with pytest.raises(ValueError, match="escapes"):
            git_commit(str(tmp_path), "evil", paths=["../../etc/shadow"])


# --- Server tool integration (via mocked vault) ---


class TestGitToolsInServer:
    """Test that server.py git tools handle errors gracefully."""

    @patch("vault_mcp.server._get_vault")
    @patch("vault_mcp.server.git_log")
    def test_git_log_tool_success(self, mock_git_log, mock_get_vault):
        from vault_mcp.server import git_log_tool

        mock_vault = MagicMock()
        mock_vault.path = "/fake/vault"
        mock_get_vault.return_value = mock_vault
        mock_git_log.return_value = [
            {"hash": "abc", "short_hash": "ab", "author": "pw", "date": "2026-04-13", "message": "test"},
        ]
        result = git_log_tool()
        assert '"count": 1' in result

    @patch("vault_mcp.server._get_vault")
    @patch("vault_mcp.server.git_log")
    def test_git_log_tool_not_a_repo(self, mock_git_log, mock_get_vault):
        from vault_mcp.server import git_log_tool

        mock_vault = MagicMock()
        mock_vault.path = "/fake/vault"
        mock_get_vault.return_value = mock_vault
        mock_git_log.side_effect = NotAGitRepo("not a git repository")
        result = git_log_tool()
        assert "error" in result
        assert "not a git repository" in result

    @patch("vault_mcp.server._get_vault")
    @patch("vault_mcp.server.git_diff")
    def test_git_diff_tool_git_not_available(self, mock_git_diff, mock_get_vault):
        from vault_mcp.server import git_diff_tool

        mock_vault = MagicMock()
        mock_vault.path = "/fake/vault"
        mock_get_vault.return_value = mock_vault
        mock_git_diff.side_effect = GitNotAvailable("Git is not installed")
        result = git_diff_tool()
        assert "error" in result
        assert "not installed" in result

    @patch("vault_mcp.server._get_vault")
    def test_git_commit_tool_read_only(self, mock_get_vault):
        from vault_mcp.server import git_commit_tool

        mock_vault = MagicMock()
        mock_vault.config.read_only = True
        mock_get_vault.return_value = mock_vault
        result = git_commit_tool("test commit")
        assert "read-only" in result

    @patch("vault_mcp.server._get_vault")
    @patch("vault_mcp.server.git_commit")
    def test_git_commit_tool_parses_paths(self, mock_git_commit, mock_get_vault):
        from vault_mcp.server import git_commit_tool

        mock_vault = MagicMock()
        mock_vault.path = "/fake/vault"
        mock_vault.config.read_only = False
        mock_get_vault.return_value = mock_vault
        mock_git_commit.return_value = {"hash": "abc", "short_hash": "ab", "message": "test", "files_changed": 2}

        git_commit_tool("test commit", "notes/a.md, notes/b.md")
        mock_git_commit.assert_called_once_with(
            "/fake/vault", "test commit", paths=["notes/a.md", "notes/b.md"]
        )

    @patch("vault_mcp.server._get_vault")
    @patch("vault_mcp.server.git_blame")
    def test_git_blame_tool_returns_structured(self, mock_blame, mock_get_vault):
        from vault_mcp.server import git_blame_tool

        mock_vault = MagicMock()
        mock_vault.path = "/fake/vault"
        mock_get_vault.return_value = mock_vault
        mock_blame.return_value = [
            {"line_number": 1, "content": "hello", "hash": "abc", "short_hash": "ab", "author": "pw", "date": "123"},
        ]
        result = git_blame_tool("notes/test.md")
        assert '"total_lines": 1' in result

    @patch("vault_mcp.server._get_vault")
    @patch("vault_mcp.server.git_history")
    def test_git_history_tool_returns_versions(self, mock_history, mock_get_vault):
        from vault_mcp.server import git_history_tool

        mock_vault = MagicMock()
        mock_vault.path = "/fake/vault"
        mock_get_vault.return_value = mock_vault
        mock_history.return_value = [
            {"hash": "abc", "short_hash": "ab", "author": "pw", "date": "2026-04-13", "message": "test", "diff": "+line"},
        ]
        result = git_history_tool("notes/test.md")
        assert '"count": 1' in result
