from dataclasses import dataclass
from fnmatch import fnmatch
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
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
    }

    # Never index likely secrets: indexed text is later sent to an LLM.
    SECRET_PATTERNS = (
        ".env",
        ".env.*",
        "*.pem",
        "*.key",
        "id_rsa*",
        "id_ed25519*",
        "credentials*.json",
        "secrets.*",
    )

    MAX_INDEXABLE_BYTES = 300_000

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
        "config",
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
        ignore_patterns = self._read_ignore_file(repository_path)

        for path in repository_path.rglob("*"):
            # Symlinks can point outside the repository, so skip them.
            if path.is_symlink() or not path.is_file():
                continue

            relative = path.relative_to(repository_path)

            if self._should_ignore(relative, ignore_patterns):
                continue

            language, file_type = self._classify_file(relative)
            size = path.stat().st_size

            files.append(
                FileInfo(
                    path=relative.as_posix(),
                    extension=path.suffix.lower(),
                    size_bytes=size,
                    line_count=(
                        self._count_lines(path) if size <= self.MAX_INDEXABLE_BYTES else 0
                    ),
                    language=language,
                    file_type=file_type,
                    indexable=(
                        self._is_indexable(file_type)
                        and language != "unknown"
                        and size <= self.MAX_INDEXABLE_BYTES
                    ),
                )
            )

        return sorted(
            files,
            key=lambda file: file.path,
        )

    def _read_ignore_file(self, repository_path: Path) -> list[str]:
        ignore_file = repository_path / ".devresearchignore"

        if ignore_file.is_symlink() or not ignore_file.is_file():
            return []

        return [
            line.strip()
            for line in ignore_file.read_text(errors="ignore").splitlines()
            if line.strip() and not line.startswith("#")
        ]

    def _should_ignore(
        self,
        path: Path,
        ignore_patterns: list[str] | None = None,
    ) -> bool:
        """
        Determine whether a repository-relative path should be ignored.
        """

        if path.name in self.IGNORED_FILES:
            return True

        if any(fnmatch(path.name, p) for p in self.SECRET_PATTERNS):
            return True

        if any(part in self.IGNORED_DIRECTORIES for part in path.parts):
            return True

        relative = path.as_posix()

        for pattern in ignore_patterns or []:
            if pattern.endswith("/"):
                if pattern.rstrip("/") in path.parts[:-1]:
                    return True
            elif fnmatch(relative, pattern) or fnmatch(path.name, pattern):
                return True

        return False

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
            or "tests" in path_parts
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