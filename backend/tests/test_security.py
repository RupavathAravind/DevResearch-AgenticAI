import pytest

from app.api.security import check_request


@pytest.mark.parametrize(
    "method,path,headers,key,expected",
    [
        ("POST", "/runs/1/approve", {"origin": "https://evil.example", "host": "localhost:8000"}, None, 403),
        ("POST", "/runs/1/approve", {"origin": "null", "host": "localhost:8000"}, None, 403),
        ("POST", "/tasks", {"origin": "http://localhost:8000", "host": "localhost:8000"}, None, None),
        ("GET", "/runs", {}, "k", 401),
        ("GET", "/runs", {"x-api-key": "wrong"}, "k", 401),
        ("GET", "/runs", {"x-api-key": "k"}, "k", None),
        ("GET", "/health", {}, "k", None),
    ],
)
def test_check_request(method, path, headers, key, expected):
    refusal = check_request(method, path, headers, key)

    assert (refusal[0] if refusal else None) == expected
