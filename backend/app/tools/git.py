import base64
import os
import re
import shutil
import subprocess
from pathlib import Path

GITHUB_URL = re.compile(
    r"^https://github\.com/(?P<owner>[A-Za-z0-9][A-Za-z0-9-]*)/"
    r"(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)
BRANCH_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,200}$")


class GitError(Exception):
    """Raised when a Git operation fails."""


def parse_github_url(url: str) -> tuple[str, str]:
    """Return (owner, repo). Only plain https GitHub URLs are accepted."""

    match = GITHUB_URL.match(url.strip())

    if not match or match["repo"] in {".", ".."}:
        raise GitError(
            "Only https://github.com/<owner>/<repository> URLs are supported."
        )

    return match["owner"], match["repo"]


def validate_branch(name: str) -> str:
    if not BRANCH_NAME.match(name) or ".." in name or name.endswith((".lock", "/")):
        raise GitError(f"Invalid branch name: {name!r}")

    return name


def run_git(
    args: list[str],
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 300,
) -> str:
    """Run git without a shell, with repository hooks disabled."""

    command = ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.symlinks=false"]

    try:
        result = subprocess.run(
            command + args,
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})},
        )
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"git {args[0]} timed out.") from exc
    except FileNotFoundError as exc:
        raise GitError("git is not installed or the directory is missing.") from exc
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.strip() or exc.stdout.strip() or "Unknown git error."
        raise GitError(f"git {args[0]} failed: {message}") from exc

    return result.stdout


def auth_env(token: str) -> dict[str, str]:
    """Pass a GitHub token through the environment, not the command line."""

    credentials = base64.b64encode(f"x-access-token:{token}".encode()).decode()

    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {credentials}",
    }


class GitService:
    def __init__(self, workspace_root: str | Path | None = None):
        if workspace_root is None:
            workspace_root = os.getenv("DEVRESEARCH_WORKSPACES") or (
                Path(__file__).resolve().parents[3] / ".devresearch" / "workspaces"
            )

        self.workspace_root = Path(workspace_root).resolve()

    def clone_repository(
        self,
        repository_url: str,
        project_id: int,
        branch: str | None = None,
        token: str | None = None,
    ) -> Path:
        """
        Clone a GitHub repository into an isolated project workspace.
        """

        parse_github_url(repository_url)
        project_workspace = self.workspace_root / f"project_{project_id}"
        repository_path = project_workspace / "repository"

        if repository_path.exists():
            raise GitError(f"Repository workspace already exists: {repository_path}")

        project_workspace.mkdir(parents=True, exist_ok=True)
        args = ["clone"]

        if branch:
            args += ["--branch", validate_branch(branch)]

        args += ["--", repository_url.strip(), str(repository_path)]

        try:
            run_git(args, env=auth_env(token) if token else None)
        except GitError:
            # Leave nothing behind, otherwise every retry would fail.
            shutil.rmtree(repository_path, ignore_errors=True)
            raise

        return repository_path

    def update_repository(
        self,
        repository_path: Path,
        branch: str,
        token: str | None = None,
    ) -> str:
        """Bring the base clone up to date with its remote branch."""

        branch = validate_branch(branch)
        run_git(
            ["fetch", "--", "origin", branch],
            cwd=repository_path,
            env=auth_env(token) if token else None,
        )
        # Safe: agents work in separate clones, never in this checkout.
        run_git(["reset", "--hard", "FETCH_HEAD"], cwd=repository_path)
        return self.get_commit_sha(repository_path)

    def get_commit_sha(self, repository_path: Path) -> str:
        return run_git(["rev-parse", "HEAD"], cwd=repository_path, timeout=30).strip()

    def create_task_workspace(
        self,
        source: Path,
        destination: Path,
        branch: str,
    ) -> str:
        """
        Copy a repository into its own clone on a new branch.

        Returns the base commit. The source checkout is never modified.
        """

        if destination.exists():
            raise GitError(f"Task workspace already exists: {destination}")

        destination.parent.mkdir(parents=True, exist_ok=True)
        run_git(["clone", "--no-hardlinks", "--", str(source), str(destination)])
        run_git(["checkout", "-b", validate_branch(branch)], cwd=destination)
        return self.get_commit_sha(destination)

    def diff(self, repository_path: Path, files: list[str], base: str = "HEAD") -> str:
        """Diff of the given files, including newly created ones."""

        if not files:
            return ""

        run_git(["add", "--intent-to-add", "--force", "--", *files], cwd=repository_path)
        return run_git(
            ["diff", "--no-ext-diff", "--no-textconv", base, "--", *files],
            cwd=repository_path,
        )

    def current_branch(self, repository_path: Path) -> str:
        return run_git(
            ["rev-parse", "--abbrev-ref", "HEAD"], cwd=repository_path, timeout=30
        ).strip()

    def commit(self, repository_path: Path, files: list[str], message: str) -> str:
        """Commit only the files the agent is known to have changed."""

        run_git(["add", "--force", "--", *files], cwd=repository_path)
        run_git(
            [
                "-c", "user.name=DevResearch",
                "-c", "user.email=devresearch@users.noreply.github.com",
                "commit", "--no-gpg-sign", "-m", message,
            ],
            cwd=repository_path,
        )
        return self.get_commit_sha(repository_path)

    def push(self, repository_path: Path, url: str, branch: str, token: str) -> None:
        parse_github_url(url)
        branch = validate_branch(branch)
        run_git(
            ["push", "--", url, f"{branch}:refs/heads/{branch}"],
            cwd=repository_path,
            env=auth_env(token),
        )
