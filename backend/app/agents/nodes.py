"""One method per pipeline step. Each reads and updates the shared RunState."""

from collections.abc import Callable
from typing import Protocol

from app.agent_settings import AgentSettings
from app.agents import schemas
from app.agents.prompts import section, system_prompt, untrusted
from app.agents.state import Event, EventSink, RunState
from app.execution.sandbox import TestResult
from app.llm.client import LLM, Usage, ask_json
from app.tools.filesystem import Workspace, WorkspaceError
from app.tools.web_research import Researcher

MAX_CONTEXT_CHARS = 60_000
MAX_FILE_CHARS = 20_000


class Sandbox(Protocol):
    def run_tests(self, repository) -> TestResult: ...


class Nodes:
    def __init__(
        self,
        llm: LLM,
        workspace: Workspace,
        retrieve: Callable[[str], list],
        sandbox: Sandbox,
        diff: Callable[[list[str]], str],
        settings: AgentSettings,
        researcher: Researcher | None = None,
        emit: EventSink = lambda event: None,
    ):
        self.llm = llm
        self.workspace = workspace
        self.retrieve = retrieve
        self.sandbox = sandbox
        self.diff = diff
        self.settings = settings
        self.researcher = researcher
        self.emit = emit
        self.usage = Usage()

    # helpers ---------------------------------------------------------------

    def _say(self, agent: str, event_type: str, message: str, **data) -> None:
        self.emit(Event(agent, event_type, message, data))

    def _ask(self, role: str, schema, *parts: str):
        prompt = "\n\n".join(p for p in parts if p)
        return ask_json(self.llm, self.usage, system_prompt(role), prompt, schema)

    def _task(self, state: RunState) -> str:
        return f"Task: {state.title}\n{untrusted('Task description', state.description)}"

    def _files(self, state: RunState, extra: list[str] | None = None) -> str:
        """Current contents of the files most relevant to the task."""

        planned = [f for step in (state.plan or {}).get("steps", []) for f in step["files"]]
        retrieved = [c["file_path"] for c in state.code_context]
        wanted = list(
            dict.fromkeys(
                [*(extra or []), *state.changed_files, *planned, *retrieved]
            )
        )
        if not self.settings.retrieval_enabled:
            # Baseline for comparisons: no search, just files in listing order.
            wanted = list(dict.fromkeys([*wanted, *self.workspace.list_files()]))

        blocks: list[str] = []
        used = 0

        for path in wanted:
            try:
                content = self.workspace.read(path)
            except (WorkspaceError, OSError):
                continue

            if len(content) > MAX_FILE_CHARS:
                content = content[:MAX_FILE_CHARS] + "\n... (truncated)"

            if used + len(content) > MAX_CONTEXT_CHARS:
                continue

            used += len(content)
            blocks.append(untrusted(f"File {path}", content))

        listing = "\n".join(self.workspace.list_files()[:300])
        return "\n\n".join([untrusted("Repository files", listing), *blocks])

    # nodes -----------------------------------------------------------------

    def requirements(self, state: RunState) -> None:
        result = self._ask("requirements", schemas.Requirements, self._task(state))
        state.requirements = result.model_dump()
        self._say("requirements", "completed", result.summary)

    def research(self, state: RunState) -> None:
        if not self.settings.research_enabled or self.researcher is None:
            return

        queries = self._ask(
            "research_queries",
            schemas.ResearchQueries,
            self._task(state),
            section("Requirements", state.requirements),
        ).queries[:3]
        sources = []

        for query in queries:
            self._say("research", "search", f"Searching: {query}")
            sources += self.researcher.search(query)

        state.sources = list({s.url: s.to_dict() for s in sources}.values())[:8]

        if not state.sources:
            self._say("research", "skipped", "No external sources found.")
            return

        report = self._ask(
            "research",
            schemas.ResearchReport,
            self._task(state),
            *[untrusted(f"Source {s['url']}", s["content"]) for s in state.sources],
        )
        # Keep only links that really came from the search results.
        known = {s["url"] for s in state.sources}
        report.documentation = [u for u in report.documentation if u in known]
        state.research = report.model_dump()
        self._say("research", "completed", report.recommended_solution)

    def analyze_code(self, state: RunState) -> None:
        if not self.settings.retrieval_enabled:
            return

        queries = [state.title, *(state.requirements or {}).get("search_queries", [])][:6]
        best: dict[tuple, dict] = {}

        for query in queries:
            for result in self.retrieve(query):
                chunk = result.chunk
                key = (chunk.file_path, chunk.start_line)

                if key not in best or result.score > best[key]["score"]:
                    best[key] = {
                        "file_path": chunk.file_path,
                        "name": chunk.name,
                        "start_line": chunk.start_line,
                        "end_line": chunk.end_line,
                        "score": round(result.score, 4),
                    }

        state.code_context = sorted(best.values(), key=lambda c: -c["score"])[:12]
        files = list(dict.fromkeys(c["file_path"] for c in state.code_context))
        self._say("codebase", "completed", "Relevant files: " + ", ".join(files[:8]))

    def plan(self, state: RunState) -> None:
        if not self.settings.planning_enabled:
            return

        result = self._ask(
            "planner",
            schemas.Plan,
            self._task(state),
            section("Requirements", state.requirements),
            untrusted("Research report", str(state.research)),
            self._files(state),
        )
        state.plan = result.model_dump()
        self._say("planner", "completed", f"Plan has {len(result.steps)} steps.")

    def baseline(self, state: RunState) -> None:
        """Run the untouched tests so the reviewer can spot regressions."""

        result = self.sandbox.run_tests(self.workspace.root)
        state.baseline = result.to_dict()
        self._say(
            "tester",
            "baseline",
            f"Before changes: {result.tests_passed} passed, {result.tests_failed} failed.",
        )

    def code(self, state: RunState) -> None:
        state.iteration += 1
        self._say("coder", "started", f"Attempt {state.iteration}")
        feedback = untrusted("Feedback from the previous attempt", state.feedback) if state.feedback else ""
        changed = self._write(
            state,
            "coder",
            "code",
            self._task(state),
            section("Requirements", state.requirements),
            section("Plan", state.plan),
            feedback,
            self._files(state),
        )
        state.feedback = ""

        if changed:
            state.changed_files = sorted(set(state.changed_files) | set(changed))

    def write_tests(self, state: RunState) -> None:
        if not self.settings.generate_tests:
            return

        feedback = untrusted("Problem with your earlier tests", state.feedback) if state.feedback else ""
        changed = self._write(
            state,
            "tester",
            "tests",
            self._task(state),
            section("Requirements", state.requirements),
            feedback,
            untrusted("Diff so far", self.diff(state.changed_files)),
            self._files(state, extra=state.test_files),
        )
        state.feedback = ""
        state.test_files = sorted(set(state.test_files) | set(changed))
        state.changed_files = sorted(set(state.changed_files) | set(changed))

    def _write(
        self, state: RunState, agent: str, allow: str, *parts: str
    ) -> list[str]:
        """Ask for changes and apply them, letting the model fix a bad patch once."""

        role = "coder" if allow == "code" else "tester"
        error = ""

        for _ in range(2):
            result = self._ask(role, schemas.CodeChanges, *parts, error)

            try:
                changed = self.workspace.apply(
                    [(e.path, e.search, e.replace) for e in result.edits],
                    [(f.path, f.content) for f in result.new_files],
                    allow=allow,
                )
            except WorkspaceError as exc:
                error = f"Your changes were rejected and nothing was written: {exc}"
                self._say(agent, "rejected_edit", str(exc))
                continue

            self._say(agent, "edited", result.explanation, files=changed)
            return changed

        state.errors.append(error)
        return []

    def run_tests(self, state: RunState) -> None:
        self._say("tester", "started", "Running tests in the sandbox")
        result = self.sandbox.run_tests(self.workspace.root)
        state.test_results.append(result.to_dict())
        state.diff = self.diff(state.changed_files)
        outcome = "passed" if result.passed else f"failed ({result.category})"
        self._say(
            "tester",
            "result",
            f"Tests {outcome}: {result.tests_passed} passed, {result.tests_failed} failed.",
        )

    def analyze_failure(self, state: RunState) -> None:
        last = state.test_results[-1]
        result = self._ask(
            "failure",
            schemas.FailureAnalysis,
            self._task(state),
            section("Requirements", state.requirements),
            f"Failure category: {last['category']}",
            section("Test files written in this run", state.test_files),
            untrusted("Test output", last["output"][-8000:]),
            untrusted("Diff", state.diff),
            self._files(state, extra=state.test_files),
        )
        state.failure = result.model_dump()
        state.feedback = (
            f"Root cause: {result.root_cause}\n"
            f"Recommended change: {result.recommended_change}\n"
            f"Test output:\n{last['output'][-4000:]}"
        )
        self._say("failure_analyzer", "completed", result.root_cause)

    def review(self, state: RunState) -> None:
        if not self.settings.review_enabled:
            state.review = None
            return

        tests = {k: v for k, v in state.test_results[-1].items() if k != "output"}
        before = {k: v for k, v in (state.baseline or {}).items() if k != "output"}
        result = self._ask(
            "reviewer",
            schemas.Review,
            self._task(state),
            section("Requirements", state.requirements),
            section("Plan", state.plan),
            section("Tests before changes", before),
            section("Tests after changes", tests),
            untrusted("Research report", str(state.research)),
            untrusted("Diff", state.diff),
        )
        state.review = result.model_dump()
        self._say("reviewer", "completed", f"{result.decision} ({result.score}/10)")

        if result.decision == "REJECT":
            issues = "\n".join(f"- {i.severity}: {i.description}" for i in result.issues)
            state.feedback = f"The reviewer rejected the patch:\n{issues}"

    def finalize(self, state: RunState) -> None:
        rejected = (state.review or {}).get("decision") == "REJECT"

        if not state.diff.strip():
            state.status = "failed"
            state.errors.append("No code changes were produced.")
        elif not state.tests_passed:
            state.status = "failed"
        elif rejected:
            state.status = "rejected_by_review"
        else:
            state.status = "awaiting_approval"

        self._say("orchestrator", "finished", f"Run finished: {state.status}")
