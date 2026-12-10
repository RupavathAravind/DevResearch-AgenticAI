"""Runs a repository's tests inside a locked-down, disposable Docker container."""

import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from app.agent_settings import SandboxSettings

MAX_OUTPUT_CHARS = 20_000


class SandboxError(Exception):
    """The sandbox itself could not run (not a test failure)."""


@dataclass
class TestResult:
    passed: bool
    exit_code: int
    output: str
    duration: float
    tests_passed: int = 0
    tests_failed: int = 0
    category: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def count_tests(output: str) -> tuple[int, int]:
    """Read (passed, failed) from pytest or unittest summary output."""

    ran = re.search(r"^Ran (\d+) tests? in ", output, re.MULTILINE)

    if ran:
        problems = sum(
            int(n)
            for n in re.findall(r"(?:failures|errors)=(\d+)", output[ran.end() :])
        )
        skipped = sum(int(n) for n in re.findall(r"skipped=(\d+)", output[ran.end() :]))
        return max(int(ran[1]) - problems - skipped, 0), problems

    lines = [
        line
        for line in output.splitlines()
        if re.search(r"\d+ (passed|failed|errors?)\b.* in [\d.]+s", line)
    ]

    if not lines:
        return 0, 0

    counts = {kind: int(n) for n, kind in re.findall(r"(\d+) (passed|failed|error)", lines[-1])}
    return counts.get("passed", 0), counts.get("failed", 0) + counts.get("error", 0)


def categorize(exit_code: int, output: str) -> str:
    checks = [
        ("SYNTAX_ERROR", r"\b(SyntaxError|IndentationError)\b"),
        ("IMPORT_ERROR", r"\b(ImportError|ModuleNotFoundError)\b"),
        ("TYPE_ERROR", r"\bTypeError\b"),
        ("CONFIGURATION_ERROR", r"ImproperlyConfigured|INTERNALERROR|usage: "),
    ]

    if exit_code == 124:
        return "TIMEOUT"
    if exit_code == 137:
        return "ENVIRONMENT_ERROR"
    if exit_code == 5:
        return "NO_TESTS"

    for name, pattern in checks:
        if re.search(pattern, output):
            return name

    return "TEST_FAILURE"


def evaluate(exit_code: int, output: str, duration: float) -> TestResult:
    passed_count, failed_count = count_tests(output)
    # Exit code 0 with no tests run proves nothing.
    passed = exit_code == 0 and passed_count > 0
    category = None if passed else categorize(exit_code, output)

    if exit_code == 0 and not passed:
        category = "NO_TESTS"

    return TestResult(
        passed, exit_code, output, round(duration, 2), passed_count, failed_count, category
    )


def _copy_repository(source: Path, destination: Path) -> None:
    def ignore(directory: str, names: list[str]) -> set[str]:
        return {
            n
            for n in names
            if n in {".git", ".venv", "venv", "node_modules", "__pycache__"}
            or n == ".env"
            or n.startswith(".env.")
            or os.path.islink(os.path.join(directory, n))
        }

    shutil.copytree(source, destination, ignore=ignore)


def _make_writable(root: Path) -> None:
    # The container user may differ from the host user. The parent temporary
    # directory stays private (0700), so this does not expose the copy.
    for path in [root, *root.rglob("*")]:
        path.chmod(0o777 if path.is_dir() else 0o666)


class DockerSandbox:
    def __init__(self, settings: SandboxSettings | None = None):
        self.settings = settings or SandboxSettings()

    def command(
        self, name: str, work: Path, deps: Path, argv: list[str], network: str
    ) -> list[str]:
        s = self.settings
        if hasattr(os, "getuid"):
            uid = os.getuid()
            user = f"{uid}:{os.getgid()}" if uid != 0 else "65534:65534"
        else:
            # Windows has no POSIX ids. Docker Desktop's bind mounts are
            # accessible to any container user, so run as an unprivileged one.
            user = "1000:1000"

        # No host environment variables are forwarded, so API keys stay outside.
        return [
            "docker", "run", "--rm", "--name", name,
            "--network", network,
            "--memory", s.memory, "--memory-swap", s.memory,
            "--cpus", str(s.cpus),
            "--pids-limit", str(s.pids),
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--read-only",
            "--tmpfs", "/tmp:rw,size=256m",
            "--user", user,
            "--log-driver", "none",
            "--env", "HOME=/tmp",
            "--env", "PYTHONDONTWRITEBYTECODE=1",
            "--env", "PYTHONPATH=/deps:/work",
            "--volume", f"{work}:/work",
            "--volume", f"{deps}:/deps",
            "--workdir", "/work",
            s.image,
            *argv,
        ]

    def run_tests(self, repository: Path) -> TestResult:
        with tempfile.TemporaryDirectory(prefix="devresearch-") as temporary:
            work = Path(temporary) / "work"
            deps = Path(temporary) / "deps"
            _copy_repository(Path(repository), work)
            deps.mkdir()
            _make_writable(work)
            _make_writable(deps)

            if self.settings.install_dependencies and (work / "requirements.txt").is_file():
                # The only step with network access; it holds no secrets.
                code, output, seconds = self._run(
                    work,
                    deps,
                    ["python", "-m", "pip", "install", "--no-cache-dir",
                     "--target", "/deps", "-r", "requirements.txt"],
                    "bridge",
                    max(self.settings.timeout_seconds, 600),
                )

                if code != 0:
                    return TestResult(
                        False, code, output, round(seconds, 2), category="DEPENDENCY_ERROR"
                    )

            code, output, seconds = self._run(
                work,
                deps,
                shlex.split(self.settings.test_command),
                "none",
                self.settings.timeout_seconds,
            )
            return evaluate(code, output, seconds)

    def _run(
        self, work: Path, deps: Path, argv: list[str], network: str, timeout: int
    ) -> tuple[int, str, float]:
        name = f"devresearch-{uuid.uuid4().hex[:12]}"
        started = time.monotonic()

        with tempfile.TemporaryFile() as log:
            try:
                code = subprocess.run(
                    self.command(name, work, deps, argv, network),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=timeout,
                ).returncode
            except FileNotFoundError as exc:
                raise SandboxError("Docker is not installed.") from exc
            except subprocess.TimeoutExpired:
                subprocess.run(["docker", "kill", name], capture_output=True, timeout=30)
                code = 124

            size = log.seek(0, os.SEEK_END)
            log.seek(max(size - MAX_OUTPUT_CHARS, 0))
            output = log.read().decode(errors="replace")

        # 125 means Docker could not start the container at all.
        if code == 125:
            raise SandboxError(f"Docker could not start the sandbox: {output[-500:]}")

        return code, output, time.monotonic() - started
