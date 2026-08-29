from dataclasses import dataclass
from pathlib import Path


@dataclass
class FileInfo:
    path: str
    extension: str
    size_bytes: int
    line_count: int
    language: str
    file_type: str
    indexable: bool


class RepositoryInspector:
    """
    Inspects a cloned repository and discovers files
    that may be useful for code intelligence.
    """

    IGNORED_DIRECTORIES = {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "dist",
        "build",
    }

    IGNORED_FILES = {
        ".DS_Store",
        "Thumbs.db",
    }

    LANGUAGE_BY_EXTENSION = {
        ".py": "python",
        ".js": "javascript",
        ".jsx": "javascript",
        ".ts": "typescript",
        ".tsx": "typescript",
        ".java": "java",
        ".go": "go",
        ".rs": "rust",
        ".cpp": "cpp",
        ".cc": "cpp",
        ".c": "c",
        ".h": "c",
        ".hpp": "cpp",
        ".cs": "csharp",
        ".rb": "ruby",
        ".php": "php",
        ".swift": "swift",
        ".kt": "kotlin",
        ".kts": "kotlin",
        ".sql": "sql",
        ".html": "html",
        ".css": "css",
        ".scss": "scss",
        ".json": "json",
        ".yaml": "yaml",
        ".yml": "yaml",
        ".toml": "toml",
        ".md": "markdown",
        ".txt": "text",
    }

    INDEXABLE_FILE_TYPES = {
        "source",
        "test",
        "documentation",
    }

    def inspect(self, repository_path: Path) -> list[FileInfo]:
        """
        Scan a repository and return metadata for discovered files.
        """

        if not repository_path.exists():
            raise FileNotFoundError(
                f"Repository does not exist: {repository_path}"
            )

        if not repository_path.is_dir():
            raise ValueError(
                f"Repository path is not a directory: {repository_path}"
            )

        files: list[FileInfo] = []

        for path in repository_path.rglob("*"):
            if not path.is_file():
                continue

            if self._should_ignore(path):
                continue

            language, file_type = self._classify_file(path)

            files.append(
                FileInfo(
                    path=str(path.relative_to(repository_path)),
                    extension=path.suffix.lower(),
                    size_bytes=path.stat().st_size,
                    line_count=self._count_lines(path),
                    language=language,
                    file_type=file_type,
                    indexable=self._is_indexable(file_type),
                )
            )

        return sorted(
            files,
            key=lambda file: file.path,
        )

    def _should_ignore(self, path: Path) -> bool:
        """
        Determine whether a file should be ignored.
        """

        if path.name in self.IGNORED_FILES:
            return True

        return any(
            part in self.IGNORED_DIRECTORIES
            for part in path.parts
        )

    def _classify_file(
        self,
        path: Path,
    ) -> tuple[str, str]:
        """
        Determine the language and type of a file.
        """

        extension = path.suffix.lower()

        language = self.LANGUAGE_BY_EXTENSION.get(
            extension,
            "unknown",
        )

        path_parts = {
            part.lower()
            for part in path.parts
        }

        filename = path.name.lower()

        if (
            "test" in path_parts
            or filename.startswith("test_")
            or filename.endswith("_test.py")
        ):
            file_type = "test"

        elif filename in {
            "readme",
            "readme.md",
            "readme.txt",
        }:
            file_type = "documentation"

        elif extension in {
            ".json",
            ".yaml",
            ".yml",
            ".toml",
        }:
            file_type = "config"

        elif language != "unknown":
            file_type = "source"

        else:
            file_type = "other"

        return language, file_type

    def _count_lines(self, path: Path) -> int:
        """
        Count the number of text lines in a file.

        Invalid UTF-8 bytes are ignored so that a single
        problematic file does not break repository inspection.
        """

        try:
            return len(
                path.read_text(
                    encoding="utf-8",
                    errors="ignore",
                ).splitlines()
            )
        except OSError:
            return 0

    def _is_indexable(self, file_type: str) -> bool:
        """
        Determine whether the file should eventually
        enter the code intelligence/indexing pipeline.
        """

        return file_type in self.INDEXABLE_FILE_TYPES