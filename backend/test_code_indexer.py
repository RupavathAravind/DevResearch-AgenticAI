from pathlib import Path

from sqlalchemy import select

from app.database import SessionLocal
from app.models import CodeChunk, Repository
from app.services.code_indexer import CodeIndexer


db = SessionLocal()

try:
    repository = db.scalar(
        select(Repository).where(
            Repository.id == 1
        )
    )

    if repository is None:
        print(
            "Repository with ID 1 was not found."
        )
        print(
            "Create a repository record first."
        )
        raise SystemExit(1)

    print("Repository:")
    print(f"ID: {repository.id}")
    print(f"GitHub URL: {repository.github_url}")
    print(f"Local path: {repository.local_path}")

    if not repository.local_path:
        print(
            "Repository has no local_path."
        )
        raise SystemExit(1)

    if not Path(
        repository.local_path
    ).exists():
        print(
            "Repository local path does not exist."
        )
        raise SystemExit(1)

    indexer = CodeIndexer(db)

    result = indexer.index_repository(
        repository
    )

    print()
    print("Indexing complete")
    print("=" * 50)
    print(
        f"Files discovered: "
        f"{result.files_discovered}"
    )
    print(
        f"Files indexed: "
        f"{result.files_indexed}"
    )

    print(
        f"Files skipped: "
        f"{result.files_skipped}"
    )

    print(
        f"Chunks created: "
        f"{result.chunks_created}"
    )

    chunks = db.scalars(
        select(CodeChunk).where(
            CodeChunk.repository_id
            == repository.id
        )
    ).all()

    print()
    print(
        f"Database chunks: {len(chunks)}"
    )

    for chunk in chunks:
        print()
        print("-" * 50)
        print(f"File: {chunk.file_path}")
        print(f"Type: {chunk.node_type}")
        print(f"Name: {chunk.name}")
        print(
            f"Lines: "
            f"{chunk.start_line}-"
            f"{chunk.end_line}"
        )
        print(
            f"Embedding dimensions: "
            f"{len(chunk.embedding) if chunk.embedding else 0}"
        )
        print("Content:")
        print(chunk.content)

finally:
    db.close()