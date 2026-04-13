"""Git integration for vault-mcp — version history, diffs, blame, commits.

Uses subprocess + system git only. Zero additional dependencies.
All git commands execute with cwd=vault_root for safety.
"""

from __future__ import annotations

import os
import re
import subprocess
from typing import Any

# Maximum diff output size in characters before truncation
MAX_DIFF_CHARS = 50_000

# Default timeout for git commands in seconds
GIT_TIMEOUT = 10


class GitError(Exception):
    """Raised when a git operation fails."""


class GitNotAvailable(GitError):
    """Git binary is not installed or not on PATH."""


class NotAGitRepo(GitError):
    """The vault directory is not a git repository."""


def _validate_path_within_vault(vault_root: str, path: str) -> str:
    """Validate that a relative path stays within the vault root.

    Returns the normalized relative path.
    Raises ValueError if the path escapes the vault.
    """
    # Reject absolute paths immediately
    if os.path.isabs(path):
        raise ValueError(f"Path '{path}' escapes the vault root")

    # Normalize and resolve
    path = path.replace("\\", "/").strip("/")
    abs_path = os.path.normpath(os.path.join(vault_root, path))
    vault_norm = os.path.normpath(vault_root)

    if not abs_path.startswith(vault_norm + os.sep) and abs_path != vault_norm:
        raise ValueError(f"Path '{path}' escapes the vault root")

    return os.path.relpath(abs_path, vault_root).replace("\\", "/")


def _run_git(
    vault_root: str,
    args: list[str],
    *,
    timeout: int = GIT_TIMEOUT,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run a git command in the vault directory.

    Args:
        vault_root: Absolute path to the vault root.
        args: Git subcommand and arguments (without 'git' prefix).
        timeout: Command timeout in seconds.
        check: If True, raise GitError on non-zero exit.

    Returns:
        CompletedProcess with stdout/stderr as strings.

    Raises:
        GitNotAvailable: git binary not found.
        NotAGitRepo: vault is not a git repository.
        GitError: command failed.
    """
    cmd = ["git"] + args
    try:
        result = subprocess.run(
            cmd,
            cwd=vault_root,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        raise GitNotAvailable(
            "Git is not installed or not on PATH. "
            "Install git to use version history features."
        )
    except subprocess.TimeoutExpired:
        raise GitError(f"Git command timed out after {timeout}s: {' '.join(cmd)}")

    if check and result.returncode != 0:
        stderr = result.stderr.strip()
        # Detect "not a git repository" specifically
        if "not a git repository" in stderr.lower():
            raise NotAGitRepo(
                "This vault is not a git repository. "
                "Initialize one with: cd <vault_path> && git init"
            )
        raise GitError(f"Git command failed: {stderr}")

    return result


def _truncate_diff(text: str, max_chars: int = MAX_DIFF_CHARS) -> str:
    """Truncate diff output if it exceeds max_chars."""
    if len(text) <= max_chars:
        return text
    remaining = len(text) - max_chars
    return text[:max_chars] + f"\n\n[...truncated, {remaining} more characters]"


def _is_binary_path(vault_root: str, path: str) -> bool:
    """Check if git considers a file binary."""
    try:
        result = _run_git(
            vault_root,
            ["diff", "--numstat", "--", path],
            check=False,
        )
        # Binary files show as "-\t-\t<path>" in numstat
        if result.stdout.startswith("-\t-\t"):
            return True
    except (GitError, GitNotAvailable, NotAGitRepo):
        pass
    return False


# --- Public API ---


def git_log(
    vault_root: str,
    path: str | None = None,
    limit: int = 20,
) -> list[dict[str, str]]:
    """Get commit history for the vault or a specific file.

    Args:
        vault_root: Absolute path to the vault root.
        path: Optional relative path to get history for a specific file.
        limit: Maximum number of commits to return.

    Returns:
        List of dicts with: hash, short_hash, author, date, message.
    """
    args = [
        "log",
        f"--max-count={limit}",
        "--format=%H%n%h%n%an%n%aI%n%s%n---END---",
    ]
    if path:
        safe_path = _validate_path_within_vault(vault_root, path)
        args += ["--", safe_path]

    result = _run_git(vault_root, args)
    output = result.stdout.strip()
    if not output:
        return []

    commits = []
    entries = output.split("---END---")
    for entry in entries:
        lines = entry.strip().split("\n")
        if len(lines) < 5:
            continue
        commits.append({
            "hash": lines[0],
            "short_hash": lines[1],
            "author": lines[2],
            "date": lines[3],
            "message": lines[4],
        })

    return commits


def git_diff(
    vault_root: str,
    path: str | None = None,
) -> dict[str, Any]:
    """Show uncommitted changes (staged + unstaged) in the vault or a file.

    Args:
        vault_root: Absolute path to the vault root.
        path: Optional relative path to diff a specific file.

    Returns:
        Dict with: diff (unified diff text), files_changed (count),
        insertions, deletions, summary.
    """
    # Get combined staged + unstaged diff against HEAD
    args = ["diff", "HEAD"]
    if path:
        safe_path = _validate_path_within_vault(vault_root, path)
        args += ["--", safe_path]

    result = _run_git(vault_root, args, check=False)
    diff_text = result.stdout

    # If HEAD doesn't exist (no commits yet), diff against empty tree
    if result.returncode != 0 and "head" in result.stderr.lower():
        args = ["diff", "--cached"]
        if path:
            args += ["--", safe_path]
        result = _run_git(vault_root, args, check=False)
        diff_text = result.stdout

    # Get stat summary
    stat_args = ["diff", "HEAD", "--stat"]
    if path:
        stat_args += ["--", safe_path]
    stat_result = _run_git(vault_root, stat_args, check=False)

    # Parse shortstat for counts
    shortstat_args = ["diff", "HEAD", "--shortstat"]
    if path:
        shortstat_args += ["--", safe_path]
    shortstat_result = _run_git(vault_root, shortstat_args, check=False)
    shortstat = shortstat_result.stdout.strip()

    files_changed = 0
    insertions = 0
    deletions = 0
    if shortstat:
        m = re.search(r"(\d+) file", shortstat)
        if m:
            files_changed = int(m.group(1))
        m = re.search(r"(\d+) insertion", shortstat)
        if m:
            insertions = int(m.group(1))
        m = re.search(r"(\d+) deletion", shortstat)
        if m:
            deletions = int(m.group(1))

    return {
        "diff": _truncate_diff(diff_text),
        "files_changed": files_changed,
        "insertions": insertions,
        "deletions": deletions,
        "summary": stat_result.stdout.strip() if stat_result.stdout else "",
    }


def git_blame(
    vault_root: str,
    path: str,
) -> list[dict[str, Any]]:
    """Get line-by-line blame for a file.

    Args:
        vault_root: Absolute path to the vault root.
        path: Relative path to the file.

    Returns:
        List of dicts with: line_number, content, hash, short_hash,
        author, date.
    """
    safe_path = _validate_path_within_vault(vault_root, path)

    # Check for binary
    if _is_binary_path(vault_root, safe_path):
        raise GitError(f"Cannot blame binary file: {safe_path}")

    result = _run_git(
        vault_root,
        ["blame", "--porcelain", safe_path],
    )

    output = result.stdout
    if not output.strip():
        return []

    lines_data: list[dict[str, Any]] = []
    current: dict[str, Any] = {}
    line_number = 0

    for raw_line in output.split("\n"):
        # Header line: <hash> <orig_line> <final_line> [<num_lines>]
        header_match = re.match(
            r"^([0-9a-f]{40})\s+(\d+)\s+(\d+)",
            raw_line,
        )
        if header_match:
            current = {"hash": header_match.group(1)}
            line_number = int(header_match.group(3))
            continue

        if raw_line.startswith("author "):
            current["author"] = raw_line[7:]
        elif raw_line.startswith("author-time "):
            current["author_time"] = raw_line[12:]
        elif raw_line.startswith("summary "):
            current["summary"] = raw_line[8:]
        elif raw_line.startswith("\t"):
            # Content line — this is the actual source line
            lines_data.append({
                "line_number": line_number,
                "content": raw_line[1:],  # strip leading tab
                "hash": current.get("hash", ""),
                "short_hash": current.get("hash", "")[:8],
                "author": current.get("author", ""),
                "date": current.get("author_time", ""),
                "summary": current.get("summary", ""),
            })

    return lines_data


def git_history(
    vault_root: str,
    path: str,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Get version history for a file with diffs between versions.

    Args:
        vault_root: Absolute path to the vault root.
        path: Relative path to the file.
        limit: Maximum number of versions to return.

    Returns:
        List of dicts with: hash, short_hash, author, date, message, diff.
    """
    safe_path = _validate_path_within_vault(vault_root, path)

    # Get commits touching this file
    commits = git_log(vault_root, path=safe_path, limit=limit)

    versions: list[dict[str, Any]] = []
    for commit in commits:
        # Get the diff for this specific commit on this file
        diff_result = _run_git(
            vault_root,
            [
                "diff",
                f"{commit['hash']}~1..{commit['hash']}",
                "--",
                safe_path,
            ],
            check=False,  # First commit has no parent
        )
        diff_text = diff_result.stdout.strip()

        # If this is the first commit (no parent), show the full initial content
        if diff_result.returncode != 0 and not diff_text:
            show_result = _run_git(
                vault_root,
                ["show", f"{commit['hash']}:{safe_path}"],
                check=False,
            )
            if show_result.returncode == 0:
                diff_text = f"[initial version]\n{show_result.stdout}"

        versions.append({
            "hash": commit["hash"],
            "short_hash": commit["short_hash"],
            "author": commit["author"],
            "date": commit["date"],
            "message": commit["message"],
            "diff": _truncate_diff(diff_text),
        })

    return versions


def git_commit(
    vault_root: str,
    message: str,
    paths: list[str] | None = None,
) -> dict[str, Any]:
    """Commit changes to the vault repository.

    Args:
        vault_root: Absolute path to the vault root.
        message: Commit message.
        paths: Optional list of relative paths to commit.
               If None, commits all changes (git add -A).

    Returns:
        Dict with: hash, short_hash, message, files_changed.
    """
    if not message or not message.strip():
        raise ValueError("Commit message cannot be empty")

    if paths:
        # Validate and stage specific files
        safe_paths = [_validate_path_within_vault(vault_root, p) for p in paths]
        _run_git(vault_root, ["add", "--"] + safe_paths)
    else:
        # Stage everything
        _run_git(vault_root, ["add", "-A"])

    # Check if there's anything to commit
    status = _run_git(vault_root, ["status", "--porcelain"])
    staged = _run_git(vault_root, ["diff", "--cached", "--name-only"])
    if not staged.stdout.strip():
        return {
            "hash": None,
            "short_hash": None,
            "message": message,
            "files_changed": 0,
            "note": "Nothing to commit — working tree clean",
        }

    # Commit
    _run_git(vault_root, ["commit", "-m", message])

    # Get the commit info
    log_result = _run_git(
        vault_root,
        ["log", "-1", "--format=%H%n%h"],
    )
    log_lines = log_result.stdout.strip().split("\n")

    # Count files changed in the commit
    stat_result = _run_git(
        vault_root,
        ["diff", "--stat", "HEAD~1..HEAD"],
        check=False,
    )
    shortstat = _run_git(
        vault_root,
        ["diff", "--shortstat", "HEAD~1..HEAD"],
        check=False,
    )
    files_changed = 0
    if shortstat.stdout:
        m = re.search(r"(\d+) file", shortstat.stdout)
        if m:
            files_changed = int(m.group(1))

    return {
        "hash": log_lines[0] if len(log_lines) > 0 else None,
        "short_hash": log_lines[1] if len(log_lines) > 1 else None,
        "message": message,
        "files_changed": files_changed,
    }
