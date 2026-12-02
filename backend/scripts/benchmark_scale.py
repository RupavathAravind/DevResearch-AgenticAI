"""
Measure ingestion and search on a large repository against real PostgreSQL.

    docker compose up -d && alembic upgrade head
    python -m scripts.benchmark_scale --repo /path/to/large/repo
    python -m scripts.benchmark_scale --synthetic 2000        # generated files

It works on a temporary copy, and removes the rows it created.
Use EMBEDDING_PROVIDER=local for numbers that reflect the neural model.
"""

import argparse
import json
import os
import platform
import shutil
import tempfile
from pathlib import Path
from time import perf_counter

from sqlalchemy import delete, func, select

from app.database import SessionLocal
from app.models import CodeChunk, Project, Repository
from app.rag.embeddings import get_embedder
from app.services.code_indexer import CodeIndexer
from app.services.code_search import CodeSearchService

QUERIES = [
    "how is user authentication handled",
    "database connection settings",
    "parse command line arguments",
    "retry failed network request",
    "validate input and raise an error",
]
WORDS = "order user invoice cache session token report queue price cart".split()


def generate(root: Path, files: int) -> None:
    for i in range(files):
        a, b = WORDS[i % len(WORDS)], WORDS[(i // len(WORDS)) % len(WORDS)]
        folder = root / f"pkg_{i // 100}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{a}_{b}_{i}.py").write_text(
            "".join(
                f"def {verb}_{a}_{b}_{i}(value):\n"
                f'    """{verb} the {a} {b} record."""\n'
                f"    return value + {i + n}\n\n\n"
                for n, verb in enumerate(["load", "save", "validate", "delete"])
            )
        )


def timed(function):
    started = perf_counter()
    result = function()
    return result, perf_counter() - started


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(int(fraction * len(ordered)), len(ordered) - 1)]


def main() -> None:
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--repo", type=Path)
    source.add_argument("--synthetic", type=int, metavar="FILES")
    parser.add_argument("--rounds", type=int, default=10)
    args = parser.parse_args()

    embedder = get_embedder()

    with tempfile.TemporaryDirectory() as temporary, SessionLocal() as db:
        root = Path(temporary) / "repo"

        if args.repo:
            shutil.copytree(
                args.repo, root, symlinks=True,
                ignore=shutil.ignore_patterns(".git", "node_modules", ".venv", "venv"),
            )
        else:
            generate(root, args.synthetic)

        project = Project(name="scale-benchmark", github_url="https://github.com/local/benchmark")
        project.repository = Repository(
            github_url=project.github_url, local_path=str(root), status="ready"
        )
        db.add(project)
        db.commit()
        project_id = project.id

        try:
            repository = project.repository
            indexer = CodeIndexer(db, embedder)
            full, full_seconds = timed(lambda: indexer.index_repository(repository))

            # Edit one file that is really in the index.
            indexed = db.scalar(
                select(CodeChunk.file_path)
                .where(CodeChunk.repository_id == repository.id)
                .limit(1)
            )
            if indexed:
                with open(root / indexed, "a", encoding="utf-8") as handle:
                    handle.write("\n# changed\n")
            again, again_seconds = timed(lambda: indexer.index_repository(repository))

            search = CodeSearchService(db, embedder)
            latencies = []

            for _ in range(args.rounds):
                for query in QUERIES:
                    _, seconds = timed(lambda q=query: search.search(repository.id, q, 8))
                    latencies.append(seconds * 1000)
                    db.rollback()

            chunks = db.scalar(
                select(func.count()).where(CodeChunk.repository_id == repository.id)
            )
            print(
                json.dumps(
                    {
                        "source": str(args.repo or f"synthetic:{args.synthetic}"),
                        "machine": platform.platform(),
                        "embedding_provider": os.getenv("EMBEDDING_PROVIDER", "local"),
                        "files_indexed": full.files_indexed,
                        "chunks": chunks,
                        "full_index_seconds": round(full_seconds, 1),
                        "reindex_after_one_change_seconds": round(again_seconds, 1),
                        "files_reembedded_on_reindex": again.files_indexed,
                        "search_ms_p50": round(percentile(latencies, 0.5), 1),
                        "search_ms_p95": round(percentile(latencies, 0.95), 1),
                        "searches": len(latencies),
                    },
                    indent=2,
                )
            )
        finally:
            db.rollback()
            # The database cascades to repositories and chunks.
            db.execute(delete(Project).where(Project.id == project_id))
            db.commit()


if __name__ == "__main__":
    main()
