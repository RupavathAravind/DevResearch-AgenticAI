"""GitHub REST API calls: reading issues and opening pull requests."""

import json
import urllib.error
import urllib.request

from app.tools.git import parse_github_url

API = "https://api.github.com"


class GitHubError(Exception):
    pass


class GitHubClient:
    def __init__(self, token: str | None = None, api: str = API):
        self.token = token
        self.api = api

    def _request(self, path: str, body: dict | None = None) -> dict:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "DevResearch",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        request = urllib.request.Request(
            self.api + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
        )

        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:500]
            raise GitHubError(f"GitHub returned {exc.code}: {detail}") from exc
        except (OSError, ValueError) as exc:
            raise GitHubError(f"GitHub request failed: {exc}") from exc

    def get_issue(self, repository_url: str, number: int) -> tuple[str, str]:
        owner, repo = parse_github_url(repository_url)
        issue = self._request(f"/repos/{owner}/{repo}/issues/{int(number)}")
        return issue["title"], issue.get("body") or ""

    def create_pull_request(
        self, repository_url: str, head: str, base: str, title: str, body: str
    ) -> str:
        owner, repo = parse_github_url(repository_url)
        pull = self._request(
            f"/repos/{owner}/{repo}/pulls",
            {"title": title, "head": head, "base": base, "body": body},
        )
        return pull["html_url"]
