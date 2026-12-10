import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.execution.sandbox import DockerSandbox, count_tests, evaluate
from app.llm.client import MAX_RETRY_WAIT, HTTPClient, LLMError, extract_json, retry_wait
from app.tools.filesystem import Workspace, WorkspaceError
from app.tools.git import GitError, GitService, auth_env, parse_github_url, run_git
from app.tools.web_research import Source, classify_url, rank_sources
from conftest import git


@pytest.mark.parametrize(
    "url",
    [
        "--upload-pack=touch /tmp/pwned",
        "ext::sh -c id",
        "file:///etc",
        "/etc",
        "git@github.com:a/b.git",
        "https://evil.example/a/b",
        "https://github.com@evil.example/a/b",
        "https://github.com/a/..",
        "https://github.com/a",
    ],
)
def test_unsafe_repository_urls_are_rejected(url, tmp_path):
    with pytest.raises(GitError):
        GitService(tmp_path).clone_repository(url, 1)


def test_github_url_parsing():
    assert parse_github_url("https://github.com/a-b/c.d.git") == ("a-b", "c.d")


def test_token_is_not_stored_in_plain_text():
    assert "secret-token" not in json.dumps(auth_env("secret-token"))


def test_task_workspace_leaves_source_untouched(sample_repo, tmp_path):
    service = GitService(tmp_path)
    work = tmp_path / "work"
    base = service.create_task_workspace(sample_repo, work, "devresearch/task-1")
    (work / "settings.py").write_text("SESSION_TIMEOUT = 1\n")
    (work / "junk.log").write_text("not ours")
    service.commit(work, ["settings.py"], "change")

    assert service.get_commit_sha(work) != base
    assert service.get_commit_sha(sample_repo) == base
    assert "1200" in (sample_repo / "settings.py").read_text()
    assert service.diff(work, ["settings.py"]) == ""


@pytest.mark.parametrize(
    "path",
    [
        "../x.py",
        "/etc/passwd",
        ".git/config",
        "a/../../x",
        ".github/workflows/x.yml",
        ".env",
        "key.pem",
        "-rf",
        "C:/x",
        "a\\b",
        "./settings.py",
        "conftest.py",
        "pytest.ini",
    ],
)
def test_unsafe_writes_are_rejected(sample_repo, path):
    with pytest.raises(WorkspaceError):
        Workspace(sample_repo).apply([], [(path, "x")])


def test_symlinks_cannot_escape(sample_repo, tmp_path):
    (sample_repo / "link").symlink_to(tmp_path)

    with pytest.raises(WorkspaceError):
        Workspace(sample_repo).apply([], [("link/x.py", "x")])


def test_edits_are_all_or_nothing(sample_repo):
    workspace = Workspace(sample_repo)

    with pytest.raises(WorkspaceError):
        workspace.apply(
            [("settings.py", "1200", "5"), ("auth.py", "missing", "y")], []
        )

    assert "1200" in workspace.read("settings.py")


def test_ambiguous_edit_is_rejected(sample_repo):
    with pytest.raises(WorkspaceError, match="found 2"):
        Workspace(sample_repo).apply([("auth.py", "SESSION_TIMEOUT", "X")], [])


def test_crlf_endings_survive_edits(sample_repo):
    (sample_repo / "win.py").write_bytes(b"a = 1\r\nb = 2\r\n")
    Workspace(sample_repo).apply([("win.py", "a = 1\nb = 2", "a = 3\nb = 2")], [])

    assert (sample_repo / "win.py").read_bytes() == b"a = 3\r\nb = 2\r\n"


def test_test_writer_may_only_add_new_tests(sample_repo):
    workspace = Workspace(sample_repo)

    for path in ["tests/test_auth.py", "auth_helpers.py", "tests/data.txt"]:
        with pytest.raises(WorkspaceError):
            workspace.apply([], [(path, "x")], allow="tests")


@pytest.mark.parametrize(
    "output,expected",
    [
        ("3 passed in 0.10s", (3, 0)),
        ("=== 1 failed, 2 passed, 1 warning in 1.2s ===", (2, 1)),
        ("Ran 4 tests in 0.1s\n\nOK", (4, 0)),
        ("Ran 4 tests in 0.1s\n\nFAILED (failures=1, errors=1)", (2, 2)),
        ("no tests ran in 0.01s", (0, 0)),
    ],
)
def test_count_tests(output, expected):
    assert count_tests(output) == expected


@pytest.mark.parametrize(
    "code,output,category",
    [
        (0, "no tests ran in 0.01s", "NO_TESTS"),
        (124, "", "TIMEOUT"),
        (2, "ModuleNotFoundError: x", "IMPORT_ERROR"),
        (1, "1 failed in 1s", "TEST_FAILURE"),
        (0, "2 passed in 1s", None),
    ],
)
def test_failure_categories(code, output, category):
    assert evaluate(code, output, 1.0).category == category


def test_sandbox_command_is_locked_down(tmp_path):
    command = DockerSandbox().command("n", tmp_path, tmp_path, ["pytest"], "none")
    text = " ".join(command)

    for flag in ["--network none", "--cap-drop ALL", "no-new-privileges", "--read-only",
                 "--memory 1g", "--pids-limit"]:
        assert flag in text

    assert "--privileged" not in text
    assert "API_KEY" not in text and "TOKEN" not in text


def test_sources_are_ranked_by_trust():
    sources = [
        Source(u, "", "", classify_url(u))
        for u in [
            "https://blog.example/a",
            "https://stackoverflow.com/q/1",
            "https://docs.djangoproject.com/x",
        ]
    ]

    assert [s.source_type for s in rank_sources(sources)] == [
        "official_docs", "stackoverflow", "other",
    ]


def test_extract_json_ignores_surrounding_prose():
    assert extract_json('Sure {not json} ```json\n{"a": "}"}\n``` done') == {"a": "}"}


def serve(status, payload, seen):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, dict(self.headers), body))
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}/v1"


@pytest.mark.parametrize(
    "provider,payload,path",
    [
        (
            "anthropic",
            {"content": [{"type": "text", "text": "hi"}],
             "usage": {"input_tokens": 3, "output_tokens": 4}},
            "/v1/messages",
        ),
        (
            "openai",
            {"choices": [{"message": {"content": "hi"}}],
             "usage": {"prompt_tokens": 3, "completion_tokens": 4}},
            "/v1/chat/completions",
        ),
    ],
)
def test_llm_client(provider, payload, path, monkeypatch):
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    seen = []
    server, url = serve(200, payload, seen)
    result = HTTPClient(provider, "m", "k", base_url=url).complete("s", "p")
    server.shutdown()

    assert (result.text, result.input_tokens, result.output_tokens) == ("hi", 3, 4)
    assert seen[0][0] == path


def test_llm_client_does_not_retry_bad_requests(monkeypatch):
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    seen = []
    server, url = serve(401, {"error": "bad key"}, seen)

    with pytest.raises(LLMError, match="401"):
        HTTPClient("openai", "m", "k", base_url=url).complete("s", "p")

    server.shutdown()
    assert len(seen) == 1


def test_retry_wait_uses_retry_after_with_a_cap():
    assert retry_wait({"Retry-After": "7"}, 1.0) == 7.0
    assert retry_wait({"Retry-After": "600"}, 1.0) == MAX_RETRY_WAIT
    assert retry_wait({"Retry-After": "soon"}, 2.0) == 2.0
    assert retry_wait({}, 4.0) == 4.0


def test_llm_client_waits_as_retry_after_asks(monkeypatch):
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    waits = []
    monkeypatch.setattr("app.llm.client.time.sleep", waits.append)
    replies = iter([(429, {"Retry-After": "3"}), (200, {})])

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            status, headers = next(replies)
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            payload = {"choices": [{"message": {"content": "ok"}}], "usage": {}}
            self.wfile.write(json.dumps(payload if status == 200 else {}).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/v1"
    result = HTTPClient("openai", "m", "k", base_url=url).complete("s", "p")
    server.shutdown()

    assert result.text == "ok"
    assert waits == [3.0]


def test_base_clone_can_be_updated(sample_repo, tmp_path):
    service = GitService(tmp_path)
    base = tmp_path / "base"
    run_git(["clone", "--", str(sample_repo), str(base)])
    (sample_repo / "new.py").write_text("x = 1\n")
    git(sample_repo, "add", "-A")
    git(sample_repo, "commit", "-m", "more")

    sha = service.update_repository(base, "main")

    assert sha == service.get_commit_sha(sample_repo)
    assert (base / "new.py").exists()
