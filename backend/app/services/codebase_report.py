"""The automated codebase research task: ask a set of questions and assemble a report."""

from collections.abc import Callable, Sequence

from app.llm.client import LLM, Usage
from app.rag.answer import Source, answer_question

DEFAULT_QUESTIONS = (
    "What does this project do and who would use it?",
    "What are the main modules and what is each responsible for?",
    "Where are the entry points: how is the program started and what API or commands does it expose?",
    "What data does it store and which external services does it depend on?",
    "How is the project tested, and which important parts appear to be untested?",
)
MAX_OVERVIEW_FILES = 300


def build_report(
    questions: Sequence[str],
    retrieve: Callable[[str], list[Source]],
    llm: LLM,
    stats: dict,
    file_paths: Sequence[str],
    progress: Callable[[str], None] = lambda message: None,
) -> dict:
    usage = Usage()
    overview = "\n".join(sorted(file_paths)[:MAX_OVERVIEW_FILES])
    findings = []

    for number, question in enumerate(questions, 1):
        progress(f"Question {number}/{len(questions)}: {question}")
        findings.append(answer_question(question, retrieve(question), llm, usage, overview))

    return {
        "statistics": stats,
        "findings": findings,
        "usage": {**vars(usage), "estimated_cost": usage.cost()},
    }


def to_markdown(report: dict, title: str = "Codebase report") -> str:
    stats = report["statistics"]
    languages = ", ".join(f"{x['name']} ({x['lines']:,} lines)" for x in stats["languages"][:5])
    lines = [
        f"# {title}",
        "",
        f"{stats['files']:,} files, {stats['lines']:,} lines, {stats['chunks']:,} indexed chunks.",
        f"Languages: {languages or 'none'}.",
        "",
    ]

    for finding in report["findings"]:
        lines += [f"## {finding['question']}", "", finding["answer"], ""]

        if not finding["grounded"]:
            lines += ["*Not confirmed by any cited source.*", ""]

        lines += [
            f"- [{c['source']}] `{c['file_path']}` lines {c['start_line']}-{c['end_line']}"
            for c in finding["citations"]
        ]
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
