"""
Measure ingestion and search on a large repository against real PostgreSQL.

    docker compose up -d && alembic upgrade head
    python -m scripts.benchmark_scale --repo /path/to/large/repo
    python -m scripts.benchmark_scale --synthetic 2000        # generated files
    python -m scripts.benchmark_scale --repo PATH --queries FILE --change-files 2 \
        --output results.json

It works on a temporary copy, and removes the rows it created.
Use EMBEDDING_PROVIDER=local for numbers that reflect the neural model.
Search latency is end to end: query embedding, both SQL queries and re-ranking.
"""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import mean
from time import perf_counter

from sqlalchemy import delete, func, select, text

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


def read_queries(path: Path | None) -> list[str]:
    if path is None:
        return QUERIES
    lines = path.read_text(encoding="utf-8").splitlines()
    return [q.strip() for q in lines if q.strip() and not q.lstrip().startswith("#")]


def git_commit(path: Path | None) -> str | None:
    if path is None:
        return None
    try:
        return subprocess.run(
            ["git", "-C", str(path), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def count_lines(root: Path, paths: list[str]) -> int:
    return sum(
        len((root / p).read_text(encoding="utf-8", errors="replace").splitlines())
        for p in paths
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--repo", type=Path)
    source.add_argument("--synthetic", type=int, metavar="FILES")
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--queries", type=Path, help="one search query per line")
    parser.add_argument("--warmup", type=int, default=1, help="untimed passes first")
    parser.add_argument("--change-files", type=int, default=1, metavar="N",
                        help="indexed Python files to edit before re-indexing")
    parser.add_argument("--output", type=Path, help="also write the JSON here")
    args = parser.parse_args()

    queries = read_queries(args.queries)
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

            mine = CodeChunk.repository_id == repository.id
            chunks = db.scalar(select(func.count()).where(mine))
            indexed_files = list(db.scalars(select(CodeChunk.file_path).where(mine).distinct()))
            loc = count_lines(root, indexed_files)
            by_language = dict(
                db.execute(select(CodeChunk.language, func.count()).where(mine)
                           .group_by(CodeChunk.language)).all()
            )
            python_by_node = dict(
                db.execute(select(CodeChunk.node_type, func.count())
                           .where(mine, CodeChunk.language == "python")
                           .group_by(CodeChunk.node_type)).all()
            )

            # Edit Python files that are really in the index (any file if none).
            changed = list(db.scalars(
                select(CodeChunk.file_path).where(mine, CodeChunk.language == "python")
                .distinct().order_by(CodeChunk.file_path).limit(args.change_files)
            )) or indexed_files[: args.change_files]
            for path in changed:
                with open(root / path, "a", encoding="utf-8") as handle:
                    handle.write("\n# changed\n")
            again, again_seconds = timed(lambda: indexer.index_repository(repository))

            search = CodeSearchService(db, embedder)
            latencies = []

            for timed_pass in [False] * args.warmup + [True] * args.rounds:
                for query in queries:
                    _, seconds = timed(lambda q=query: search.search(repository.id, q, 8))
                    if timed_pass:
                        latencies.append(seconds * 1000)
                    db.rollback()

            chunks_after_reindex = db.scalar(select(func.count()).where(mine))
            result = {
                "source": str(args.repo or f"synthetic:{args.synthetic}"),
                "commit": git_commit(args.repo),
                "machine": platform.platform(),
                "python": sys.version.split()[0],
                "postgres": db.scalar(text("SHOW server_version")),
                "pgvector": db.scalar(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                ),
                "embedding_provider": os.getenv("EMBEDDING_PROVIDER", "local"),
                "embedding_model": getattr(embedder, "MODEL_NAME", type(embedder).__name__),
                "files_discovered": full.files_discovered,
                "files_indexed": full.files_indexed,
                "files_skipped": full.files_skipped,
                "loc_indexed": loc,
                "chunks": chunks,
                "chunks_by_language": by_language,
                "python_chunks_by_node_type": python_by_node,
                "full_index_seconds": round(full_seconds, 1),
                "files_per_second": round(full.files_indexed / full_seconds, 1),
                "loc_per_second": round(loc / full_seconds),
                "files_changed": changed,
                "reindex_after_one_change_seconds": round(again_seconds, 1),
                "files_reembedded_on_reindex": again.files_indexed,
                "files_unchanged_on_reindex": again.files_unchanged,
                "chunks_after_reindex": chunks_after_reindex,
                "reindex_speedup": round(full_seconds / again_seconds, 1),
                "distinct_queries": len(queries),
                "warmup_searches": args.warmup * len(queries),
                "search_ms_p50": round(percentile(latencies, 0.5), 1),
                "search_ms_p95": round(percentile(latencies, 0.95), 1),
                "search_ms_p99": round(percentile(latencies, 0.99), 1),
                "search_ms_mean": round(mean(latencies), 1),
                "searches": len(latencies),
            }
            print(json.dumps(result, indent=2))
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(json.dumps(result, indent=2) + "\n")
        finally:
            db.rollback()
            # The database cascades to repositories and chunks.
            db.execute(delete(Project).where(Project.id == project_id))
            db.commit()


if __name__ == "__main__":
    main()
