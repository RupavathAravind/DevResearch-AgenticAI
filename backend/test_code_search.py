from app.database import SessionLocal
from app.services.code_search import CodeSearchService


db = SessionLocal()

try:
    service = CodeSearchService(db)

    results = service.search(
        repository_id=1,
        query="How are vector embeddings generated?",
        limit=5,
    )

    print(f"Found {len(results)} results")

    print("\n" + "=" * 60)

    for result in results:
        chunk = result.chunk

        print(
            f"Score: {result.score:.4f}"
        )

        print(
            f"File: {chunk.file_path}"
        )

        print(
            f"Type: {chunk.node_type}"
        )

        print(
            f"Name: {chunk.name}"
        )

        print(
            f"Lines: {chunk.start_line}-{chunk.end_line}"
        )

        print("Content:")

        print(chunk.content)

        print("=" * 60)

finally:
    db.close()