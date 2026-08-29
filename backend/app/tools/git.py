from pathlib import Path
import shutil
import subprocess


class GitError(Exception):
    """Raised when a Git operation fails."""


class GitService:
    def __init__(self, workspace_root: str | None = None):
        backend_dir = Path(__file__).resolve().parents[2]
        project_root = backend_dir.parent

        if workspace_root is None:
            workspace_root = project_root / ".devresearch" / "workspaces"

        self.workspace_root = Path(workspace_root)    
        print(f"Workspace root: {self.workspace_root}")
        
    def clone_repository(
        self,
        repository_url: str,
        project_id: int,
    ) -> Path:
        """
        Clone a repository into an isolated project workspace.
        """

        self.workspace_root.mkdir(
            parents=True,
            exist_ok=True,
        )

        project_workspace = (
            self.workspace_root / f"project_{project_id}"
        )

        repository_path = project_workspace / "repository"

        # Remove an old workspace if one exists.
        if project_workspace.exists():
            if repository_path.exists():
                raise GitError(
                    f"Repository workspace already exists: {repository_path}"
                )
            
        project_workspace.mkdir(
            parents=True,
            exist_ok=True,
        )

        command = [
            "git",
            "clone",
            repository_url,
            str(repository_path),
        ]

        try:
            subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitError(
                "Git clone timed out."
            ) from exc

        except subprocess.CalledProcessError as exc:
            error_message = (
                exc.stderr.strip()
                or "Unknown Git clone error."
            )

            raise GitError(
                f"Git clone failed: {error_message}"
            ) from exc

        return repository_path

    def get_commit_sha(
        self,
        repository_path: Path,
    ) -> str:
        """
        Return the current HEAD commit SHA.
        """

        command = [
            "git",
            "-C",
            str(repository_path),
            "rev-parse",
            "HEAD",
        ]

        try:
            result = subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitError(
                "Getting commit SHA timed out."
            ) from exc

        except subprocess.CalledProcessError as exc:
            error_message = (
                exc.stderr.strip()
                or "Unable to determine commit SHA."
            )

            raise GitError(
                error_message
            ) from exc

        return result.stdout.strip()