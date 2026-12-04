"""External research sources. Only fixed API hosts are contacted."""

import json
import logging
import os
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from typing import Protocol
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

# Lower rank = more trustworthy.
SOURCE_RANK = {
    "official_docs": 1,
    "github": 2,
    "specification": 3,
    "stackoverflow": 5,
    "other": 6,
}


@dataclass
class Source:
    url: str
    title: str
    content: str
    source_type: str

    def to_dict(self) -> dict:
        return asdict(self)


class Researcher(Protocol):
    def search(self, query: str) -> list[Source]: ...


def classify_url(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()

    if host == "github.com":
        return "github"
    if host in {"www.rfc-editor.org", "datatracker.ietf.org", "www.w3.org"}:
        return "specification"
    if host == "stackoverflow.com":
        return "stackoverflow"
    if host.startswith("docs.") or host.endswith(".readthedocs.io") or host in {
        "docs.python.org",
        "developer.mozilla.org",
        "fastapi.tiangolo.com",
        "docs.djangoproject.com",
    }:
        return "official_docs"
    return "other"


def rank_sources(sources: list[Source], limit: int = 6) -> list[Source]:
    unique = {s.url: s for s in sources}.values()
    return sorted(unique, key=lambda s: SOURCE_RANK[s.source_type])[:limit]


def _request_json(url: str, body: dict | None = None, headers: dict | None = None):
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body else None,
        headers={
            "User-Agent": "DevResearch",
            "Content-Type": "application/json",
            **(headers or {}),
        },
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


class WebResearcher:
    """
    GitHub issue search, plus general web search when TAVILY_API_KEY is set.

    Search queries leave your machine, so keep research off for private code
    if that matters.
    """

    def search(self, query: str) -> list[Source]:
        sources: list[Source] = []

        for provider in (self._github, self._tavily):
            try:
                sources += provider(query[:200])
            except (OSError, ValueError, KeyError) as exc:
                logger.warning("Research provider failed: %s", exc)

        return rank_sources(sources)

    def _github(self, query: str) -> list[Source]:
        params = urllib.parse.urlencode({"q": f"{query} is:issue", "per_page": 4})
        token = os.getenv("GITHUB_TOKEN")
        data = _request_json(
            f"https://api.github.com/search/issues?{params}",
            headers={"Authorization": f"Bearer {token}"} if token else None,
        )
        return [
            Source(
                item["html_url"],
                item["title"],
                (item.get("body") or "")[:1500],
                "github",
            )
            for item in data.get("items", [])
        ]

    def _tavily(self, query: str) -> list[Source]:
        key = os.getenv("TAVILY_API_KEY")

        if not key:
            return []

        data = _request_json(
            "https://api.tavily.com/search",
            {"query": query, "max_results": 5},
            {"Authorization": f"Bearer {key}"},
        )
        return [
            Source(
                item["url"],
                item.get("title", ""),
                item.get("content", "")[:1500],
                classify_url(item["url"]),
            )
            for item in data.get("results", [])
        ]
