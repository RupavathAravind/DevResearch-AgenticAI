"""
Run the agent on a local repository without a database or web server.

    python -m app.cli search --repo ../my-project "session timeout"
    python -m app.cli stats --repo ../my-project
    python -m app.cli ask --repo ../my-project "Where are sessions expired?"
    python -m app.cli analyze --repo ../my-project --output report.md
    python -m app.cli run --repo ../my-project --title "Fix X" --description "..."
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

from app.agent_settings import AgentSettings
from app.agents.runner import execute_run
from app.agents.state import Event, RunState
from app.llm.client import HTTPClient, LLMError, Usage
from app.rag.answer import Source, answer_question
from app.rag.embeddings import get_embedder
from app.rag.retrieval import InMemoryIndex
from app.services.codebase_report import DEFAULT_QUESTIONS, build_report, to_markdown
from app.services.codebase_stats import compute_stats
from app.services.indexing_core import collect_chunks
from app.tools.git import GitError, GitService
from app.tools.web_research import WebResearcher


def build_index(path: Path) -> InMemoryIndex:
    try:
        embedder = get_embedder()
    except ImportError:
        print("Neural embeddings not installed; using keyword ranking.", file=sys.stderr)
        embedder = None

    return InMemoryIndex(collect_chunks(path).chunks, embedder)


def codebase_command(args: argparse.Namespace) -> int:
    """The stats, ask and analyze commands."""

    if not args.repo.is_dir():
        print(f"Error: {args.repo} is not a folder", file=sys.stderr)
        return 2

    if args.command == "stats":
        print(json.dumps(compute_stats(collect_chunks(args.repo).chunks), indent=2))
        return 0

    try:
        llm = HTTPClient.from_env()
        index = build_index(args.repo)

        def retrieve(question: str) -> list[Source]:
            return [Source.from_chunk(r.chunk) for r in index.search(question)]

        if args.command == "ask":
            result = answer_question(args.question, retrieve(args.question), llm, Usage())
            print(result["answer"])

            for c in result["citations"]:
                print(f"  [{c['source']}] {c['file_path']}:{c['start_line']}-{c['end_line']}")

            if not result["grounded"]:
                print("(not confirmed by any cited source)")

            return 0

        report = build_report(
            DEFAULT_QUESTIONS,
            retrieve,
            llm,
            compute_stats(index.chunks),
            list({c.file_path for c in index.chunks}),
            progress=lambda message: print(message, file=sys.stderr),
        )
    except LLMError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    args.output.write_text(to_markdown(report, f"Codebase report: {args.repo.resolve().name}"), encoding="utf-8")
    print(f"Report written to {args.output}")
    return 0


def print_event(event: Event) -> None:
    print(f"[{event.agent}] {event.message}", flush=True)


def main(argv: list[str] | None = None) -> int:
    try:
        from dotenv import find_dotenv, load_dotenv

        load_dotenv(find_dotenv(usecwd=True))
    except ImportError:
        pass

    parser = argparse.ArgumentParser(prog="devresearch")
    commands = parser.add_subparsers(dest="command", required=True)

    search = commands.add_parser("search", help="find relevant code")
    search.add_argument("query")
    search.add_argument("--repo", type=Path, required=True)

    stats = commands.add_parser("stats", help="codebase statistics (no model needed)")
    stats.add_argument("--repo", type=Path, required=True)

    ask = commands.add_parser("ask", help="answer a question with citations")
    ask.add_argument("question")
    ask.add_argument("--repo", type=Path, required=True)

    analyze = commands.add_parser("analyze", help="write a codebase report")
    analyze.add_argument("--repo", type=Path, required=True)
    analyze.add_argument("--output", type=Path, default=Path("report.md"))

    run = commands.add_parser("run", help="let the agent work on a task")
    run.add_argument("--repo", type=Path, required=True, help="a local git repository")
    run.add_argument("--title", required=True)
    run.add_argument("--description", default="")
    run.add_argument("--output", type=Path, help="folder for the workspace and report")
    run.add_argument("--no-research", action="store_true")

    args = parser.parse_args(argv)

    if args.command == "search":
        for result in build_index(args.repo).search(args.query):
            c = result.chunk
            print(f"{result.score:.3f}  {c.file_path}:{c.start_line}-{c.end_line}  {c.name or ''}")
        return 0

    if args.command in {"stats", "ask", "analyze"}:
        return codebase_command(args)

    settings = AgentSettings.from_env()
    settings.research_enabled &= not args.no_research

    try:
        llm = HTTPClient.from_env()
        output = args.output or Path(tempfile.mkdtemp(prefix="devresearch-run-"))
        output.mkdir(parents=True, exist_ok=True)
        workspace = output.resolve() / "workspace"
        GitService().create_task_workspace(
            args.repo.resolve(), workspace, "devresearch/cli-task"
        )
    except (LLMError, GitError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    index = build_index(workspace)
    state = execute_run(
        RunState(args.title, args.description or args.title),
        workspace,
        llm,
        index.search,
        settings,
        researcher=WebResearcher() if settings.research_enabled else None,
        emit=print_event,
    )

    (output / "report.json").write_text(json.dumps(state.to_dict(), indent=2))
    (output / "changes.diff").write_text(state.diff)
    print(f"\nStatus: {state.status}\nWorkspace, report and diff: {output}")

    for error in state.errors:
        print(f"Error: {error}", file=sys.stderr)

    return 0 if state.status == "awaiting_approval" else 1


if __name__ == "__main__":
    raise SystemExit(main())
