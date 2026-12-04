from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Event:
    agent: str
    event_type: str
    message: str
    data: dict = field(default_factory=dict)


EventSink = Callable[[Event], None]


@dataclass
class RunState:
    title: str
    description: str
    requirements: dict | None = None
    research: dict | None = None
    sources: list[dict] = field(default_factory=list)
    code_context: list[dict] = field(default_factory=list)
    plan: dict | None = None
    changed_files: list[str] = field(default_factory=list)
    test_files: list[str] = field(default_factory=list)
    diff: str = ""
    baseline: dict | None = None
    test_results: list[dict] = field(default_factory=list)
    failure: dict | None = None
    review: dict | None = None
    feedback: str = ""
    iteration: int = 0
    status: str = "running"
    errors: list[str] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def tests_passed(self) -> bool:
        return bool(self.test_results) and self.test_results[-1]["passed"]
