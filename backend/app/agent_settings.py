"""Agent configuration, read from environment variables."""

import os
from dataclasses import dataclass, field


def _flag(name: str, default: bool) -> bool:
    value = os.getenv(name)
    return default if value is None else value.strip().lower() in {"1", "true", "yes"}


def _number(name: str, default: float) -> float:
    return float(os.getenv(name) or default)


@dataclass
class SandboxSettings:
    image: str = "devresearch-sandbox"
    test_command: str = "python -m pytest -q -p no:cacheprovider"
    timeout_seconds: int = 120
    memory: str = "1g"
    cpus: float = 1.0
    pids: int = 256
    install_dependencies: bool = False

    @classmethod
    def from_env(cls) -> "SandboxSettings":
        return cls(
            image=os.getenv("SANDBOX_IMAGE") or cls.image,
            test_command=os.getenv("SANDBOX_TEST_COMMAND") or cls.test_command,
            timeout_seconds=int(_number("SANDBOX_TIMEOUT", cls.timeout_seconds)),
            memory=os.getenv("SANDBOX_MEMORY") or cls.memory,
            cpus=_number("SANDBOX_CPUS", cls.cpus),
            install_dependencies=_flag("SANDBOX_INSTALL_DEPS", False),
        )


@dataclass
class AgentSettings:
    max_iterations: int = 3
    research_enabled: bool = True
    planning_enabled: bool = True
    retrieval_enabled: bool = True
    review_enabled: bool = True
    generate_tests: bool = True
    sandbox: SandboxSettings = field(default_factory=SandboxSettings)

    @classmethod
    def from_env(cls) -> "AgentSettings":
        return cls(
            max_iterations=max(1, int(_number("MAX_ITERATIONS", 3))),
            research_enabled=_flag("RESEARCH_ENABLED", True),
            sandbox=SandboxSettings.from_env(),
        )
