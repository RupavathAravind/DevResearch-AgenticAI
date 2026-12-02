import pytest

from app.rag.embeddings import HashingEmbedder
from app.rag.retrieval import InMemoryIndex, tokenize
from app.services.code_chunker import CodeChunker
from app.services.indexing_core import collect_chunks
from app.services.repository_inspector import FileInfo, RepositoryInspector
from app.services.source_reader import SourceReader


def test_inspector_skips_secrets_symlinks_and_ignored(tmp_path):
    # A parent folder called "build" must not hide the whole repository.
    repo = tmp_path / "build" / "repo"
    (repo / "node_modules").mkdir(parents=True)
    (repo / "generated").mkdir()
    for name in ["app.py", ".env", "server.key", "node_modules/x.js", "generated/g.py"]:
        (repo / name).write_text("x = 1\n")
    (repo / ".devresearchignore").write_text("generated/\n")
    (tmp_path / "outside.py").write_text("secret = 1\n")
    (repo / "link.py").symlink_to(tmp_path / "outside.py")

    paths = {f.path for f in RepositoryInspector().inspect(repo)}

    assert paths == {"app.py", ".devresearchignore"}


def test_reader_blocks_traversal(tmp_path):
    (tmp_path / "repo").mkdir()
    (tmp_path / "secret").write_text("x")

    with pytest.raises(ValueError):
        SourceReader().read(tmp_path / "repo", "../secret")


def test_windows_overlap_and_terminate():
    info = FileInfo("a.js", ".js", 1, 130, "javascript", "source", True)
    content = "\n".join(f"line{i}" for i in range(130))
    chunks = CodeChunker().chunk_file(info, content)

    assert [(c.start_line, c.end_line) for c in chunks] == [(1, 60), (51, 110), (101, 130)]


def test_python_module_level_code_and_decorators_are_indexed():
    pytest.importorskip("tree_sitter_python")
    from app.services.code_parser import CodeParser

    info = FileInfo("a.py", ".py", 1, 5, "python", "source", True)
    code = "TIMEOUT = 5\n\n\n@route\ndef f():\n    return 'é'\n"
    chunks = CodeChunker().chunk_file(info, code, CodeParser())

    assert [c.node_type for c in chunks] == ["module", "function"]
    assert chunks[1].content.startswith("@route")


def test_tokenize_splits_identifiers():
    assert {"session", "timeout", "session_timeout"} <= set(tokenize("SESSION_TIMEOUT"))
    assert {"get", "user"} <= set(tokenize("getUser"))


@pytest.mark.parametrize("embedder", [None, HashingEmbedder()])
def test_search_finds_the_relevant_file(sample_repo, embedder):
    index = InMemoryIndex(collect_chunks(sample_repo).chunks, embedder)

    assert index.search("SESSION_TIMEOUT value")[0].chunk.file_path in {
        "settings.py", "auth.py",
    }
    assert index.search("fresh session test")[0].chunk.file_path == "tests/test_auth.py"
