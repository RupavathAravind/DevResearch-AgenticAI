"""The only way agents read or change files. Every path is validated."""

import re
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath

from app.services.repository_inspector import RepositoryInspector

MAX_WRITE_BYTES = 500_000

# Changing these could run code in CI or silently alter how tests are judged.
FORBIDDEN_DIRECTORIES = {".git", ".github", ".devresearch"}
TEST_CONFIG_FILES = {"conftest.py", "pytest.ini", "tox.ini", "setup.cfg", "noxfile.py"}


class WorkspaceError(Exception):
    pass


def is_test_path(path: str) -> bool:
    pure = PurePosixPath(path)
    return (
        pure.name == "tests.py"
        or pure.name.startswith("test_")
        or pure.name.endswith("_test.py")
        or any(part in {"test", "tests"} for part in pure.parts[:-1])
    )


class Workspace:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        # Every file present before the agent touched anything, including ones
        # hidden from listings by ignore rules.
        self.original = frozenset(
            p.relative_to(self.root).as_posix()
            for p in self.root.rglob("*")
            if p.is_file() and ".git" not in p.relative_to(self.root).parts
        )

    def list_files(self) -> list[str]:
        inspector = RepositoryInspector()
        return [f.path for f in inspector.inspect(self.root)]

    def resolve(self, path: str) -> Path:
        pure = PurePosixPath(path)

        if (
            not path
            or "\x00" in path
            or "\\" in path
            or pure.is_absolute()
            or ".." in pure.parts
            or re.match(r"^[A-Za-z]:", path)
            or path.startswith("-")
        ):
            raise WorkspaceError(f"Unsafe path: {path!r}")

        if any(p.lower() in FORBIDDEN_DIRECTORIES for p in pure.parts):
            raise WorkspaceError(f"Protected path: {path}")

        if any(
            fnmatch(pure.name.lower(), p) for p in RepositoryInspector.SECRET_PATTERNS
        ):
            raise WorkspaceError(f"Secret files are off limits: {path}")

        full = self.root / pure
        current = self.root

        for part in pure.parts:
            current = current / part
            if current.is_symlink():
                raise WorkspaceError(f"Symlinks are off limits: {path}")

        return full

    def read(self, path: str) -> str:
        full = self.resolve(path)

        if not full.is_file():
            raise WorkspaceError(f"File does not exist: {path}")

        if full.stat().st_size > MAX_WRITE_BYTES:
            raise WorkspaceError(f"File is too large: {path}")

        try:
            # newline="" keeps CRLF line endings intact.
            with open(full, encoding="utf-8", newline="") as handle:
                return handle.read()
        except UnicodeDecodeError as exc:
            raise WorkspaceError(f"Not a UTF-8 text file: {path}") from exc

    def apply(
        self,
        edits: list[tuple[str, str, str]],
        new_files: list[tuple[str, str]],
        allow: str = "code",
    ) -> list[str]:
        """
        Apply search/replace edits and file writes, all or nothing.

        `allow="code"` may change anything except existing tests and test
        configuration. `allow="tests"` may only write test files that did not
        exist before the run, so an agent can never weaken an existing test.
        """

        pending: dict[str, str] = {}

        for path, search, replace in edits:
            self._check_permission(path, allow)
            content = pending.get(path)
            content = self.read(path) if content is None else content

            if not search:
                raise WorkspaceError(f"Empty search text for {path}")

            if "\r\n" in content:
                search = search.replace("\r\n", "\n").replace("\n", "\r\n")
                replace = replace.replace("\r\n", "\n").replace("\n", "\r\n")

            matches = content.count(search)

            if matches != 1:
                raise WorkspaceError(
                    f"Search text must match exactly once in {path} "
                    f"(found {matches}). Quote the current file exactly."
                )

            pending[path] = content.replace(search, replace, 1)

        for path, content in new_files:
            self._check_permission(path, allow)
            full = self.resolve(path)

            if full.exists() and path in self.original:
                raise WorkspaceError(f"{path} already exists; use an edit instead.")

            pending[path] = content

        for path, content in pending.items():
            full = self.resolve(path)

            if len(content.encode()) > MAX_WRITE_BYTES or full.is_dir():
                raise WorkspaceError(f"Cannot write {path}")

            if any(p.is_file() for p in full.parents if self.root in p.parents):
                raise WorkspaceError(f"A parent of {path} is a file.")

        for path, content in pending.items():
            full = self.resolve(path)
            full.parent.mkdir(parents=True, exist_ok=True)

            with open(full, "w", encoding="utf-8", newline="") as handle:
                handle.write(content)

        return sorted(pending)

    def _check_permission(self, path: str, allow: str) -> None:
        self.resolve(path)
        pure = PurePosixPath(path)

        if str(pure) != path:
            raise WorkspaceError(f"Use a normalised relative path, not {path!r}")

        if pure.name.lower() in TEST_CONFIG_FILES:
            raise WorkspaceError(f"Test configuration is protected: {path}")

        if allow == "tests":
            if not is_test_path(path) or not path.endswith(".py"):
                raise WorkspaceError(f"Only test files may be written here: {path}")
            if path in self.original:
                raise WorkspaceError(f"Existing tests are protected: {path}")
        elif is_test_path(path):
            raise WorkspaceError(f"The coder may not change tests: {path}")
