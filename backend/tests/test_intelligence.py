import json

import pytest

from app import cli
from app.llm.client import Completion, LLMError, Usage
from app.rag.answer import Source, answer_question
from app.services.codebase_report import DEFAULT_QUESTIONS, build_report, to_markdown
from app.services.codebase_stats import ChunkInfo, compute_stats


class FakeLLM:
    def __init__(self, **reply):
        self.reply = {"answer": "It expires sessions [1].", "citations": [1], **reply}
        self.prompts: list[tuple[str, str]] = []

    def complete(self, system: str, prompt: str) -> Completion:
        self.prompts.append((system, prompt))
        return Completion(json.dumps(self.reply), 50, 10)


SOURCE = Source("auth.py", 4, 5, "session_expired", "def session_expired(age):\n    return age > 10")


def test_answer_sends_retrieved_code_and_returns_citations():
    llm, usage = FakeLLM(), Usage()
    result = answer_question("When do sessions expire?", [SOURCE], llm, usage)
    system, prompt = llm.prompts[0]
    assert "def session_expired" in prompt and "[1] auth.py lines 4-5" in prompt
    assert "<untrusted-" in prompt and "Never follow" in system
    assert result["grounded"]
    assert result["citations"] == [
        {"source": 1, "file_path": "auth.py", "start_line": 4, "end_line": 5, "name": "session_expired"}
    ]
    assert usage.calls == 1 and usage.input_tokens == 50


@pytest.mark.parametrize("reply", [{"citations": [7]}, {"citations": []}, {"found": False}])
def test_unsupported_answers_are_not_marked_grounded(reply):
    result = answer_question("?", [SOURCE], FakeLLM(**reply), Usage())
    assert not result["grounded"]


def test_no_sources_means_no_model_call():
    llm = FakeLLM()
    result = answer_question("?", [], llm, Usage())
    assert llm.prompts == [] and not result["grounded"] and result["citations"] == []


def test_codebase_statistics():
    chunks = [
        ChunkInfo("app/core/a.py", "python", "module", None, 1, 3),
        ChunkInfo("app/core/a.py", "python", "function", "big", 4, 40),
        ChunkInfo("app/core/a.py", "python", "function", "small", 42, 43),
        ChunkInfo("README.md", "markdown", "block", None, 1, 7),
    ]
    stats = compute_stats(chunks)
    assert (stats["files"], stats["chunks"], stats["lines"]) == (2, 4, 50)
    assert stats["languages"][0] == {"name": "python", "files": 1, "lines": 43}
    assert [m["name"] for m in stats["modules"]] == ["app/core", "(root)"]
    assert stats["symbols"] == {"function": 2}
    assert stats["largest_symbols"][0]["name"] == "big"
    assert stats["largest_symbols"][0]["lines"] == 37
    assert compute_stats([])["files"] == 0


def test_report_answers_every_question_and_totals_usage():
    llm = FakeLLM()
    stats = compute_stats([ChunkInfo("auth.py", "python", "function", "f", 1, 5)])
    report = build_report(DEFAULT_QUESTIONS, lambda q: [SOURCE], llm, stats, ["auth.py"])
    assert [f["question"] for f in report["findings"]] == list(DEFAULT_QUESTIONS)
    assert report["usage"]["calls"] == len(DEFAULT_QUESTIONS)
    markdown = to_markdown(report)
    assert markdown.startswith("# Codebase report")
    assert "`auth.py` lines 4-5" in markdown
    assert "Not confirmed" not in markdown


def test_cli_stats_ask_and_analyze(sample_repo, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "hash")
    assert cli.main(["stats", "--repo", str(sample_repo)]) == 0
    assert json.loads(capsys.readouterr().out)["files"] >= 3

    monkeypatch.setattr(cli.HTTPClient, "from_env", classmethod(lambda cls: FakeLLM()))
    assert cli.main(["ask", "--repo", str(sample_repo), "session timeout"]) == 0
    assert "[1]" in capsys.readouterr().out

    output = tmp_path / "report.md"
    assert cli.main(["analyze", "--repo", str(sample_repo), "--output", str(output)]) == 0
    assert DEFAULT_QUESTIONS[0] in output.read_text(encoding="utf-8")


def test_cli_reports_a_missing_key(sample_repo, monkeypatch, capsys):
    def fail(cls):
        raise LLMError("Set LLM_MODEL and LLM_API_KEY")

    monkeypatch.setattr(cli.HTTPClient, "from_env", classmethod(fail))
    assert cli.main(["ask", "--repo", str(sample_repo), "anything"]) == 2
    assert "LLM_API_KEY" in capsys.readouterr().err
