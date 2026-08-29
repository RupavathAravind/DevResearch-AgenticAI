from dataclasses import dataclass
from pathlib import Path


@dataclass
class SourceContent:
    path: str
    content: str
    line_count: int
    truncated: bool


class SourceReader:
    """
    Safely reads text source files from a repository.
    """

    DEFAULT_MAX_FILE_SIZE = 1_000_000
    DEFAULT_MAX_LINES = 20_000

    def __init__(
        self,
        max_file_size: int = DEFAULT_MAX_FILE_SIZE,
        max_lines: int = DEFAULT_MAX_LINES,
    ):
        self.max_file_size = max_file_size
        self.max_lines = max_lines

    def read(
        self,
        repository_path: Path,
        relative_path: str,
    ) -> SourceContent:
        file_path = (
            repository_path / relative_path
        ).resolve()

        repository_root = (
            repository_path.resolve()
        )

        # Prevent path traversal outside the repository.
        if not self._is_within_repository(
            file_path,
            repository_root,
        ):
            raise ValueError(
                "File path is outside the repository."
            )

        if not file_path.exists():
            raise FileNotFoundError(
                f"File does not exist: {relative_path}"
            )

        if not file_path.is_file():
            raise ValueError(
                f"Path is not a file: {relative_path}"
            )

        file_size = file_path.stat().st_size

        if file_size > self.max_file_size:
            raise ValueError(
                f"File is too large to read: "
                f"{relative_path} "
                f"({file_size} bytes)"
            )

        content = file_path.read_text(
            encoding="utf-8",
            errors="ignore",
        )

        lines = content.splitlines()

        truncated = False

        if len(lines) > self.max_lines:
            lines = lines[:self.max_lines]
            content = "\n".join(lines)
            truncated = True

        return SourceContent(
            path=relative_path,
            content=content,
            line_count=len(lines),
            truncated=truncated,
        )

    def _is_within_repository(
        self,
        file_path: Path,
        repository_root: Path,
    ) -> bool:
        try:
            file_path.relative_to(repository_root)
            return True
        except ValueError:
            return False