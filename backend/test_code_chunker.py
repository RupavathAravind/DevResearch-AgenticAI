from app.services.code_chunker import CodeChunker
from app.services.code_parser import CodeParser
from app.services.repository_inspector import FileInfo


source_code = """
class UserService:

    def get_user(self, user_id):
        return user_id

    def delete_user(self, user_id):
        return True


def create_user(name):
    return name
"""


file_info = FileInfo(
    path="services/user_service.py",
    extension=".py",
    size_bytes=len(source_code.encode("utf-8")),
    line_count=len(source_code.splitlines()),
    language="python",
    file_type="source",
    indexable=True,
)

parser = CodeParser()

nodes = parser.parse(
    source_code,
    "python",
)

chunker = CodeChunker()

chunks = chunker.create_chunks(
    file_info,
    nodes,
)

print(f"Created {len(chunks)} code chunks")

for chunk in chunks:
    print()
    print("=" * 60)
    print(f"File: {chunk.file_path}")
    print(f"Language: {chunk.language}")
    print(f"Type: {chunk.node_type}")
    print(f"Name: {chunk.name}")
    print(
        f"Lines: "
        f"{chunk.start_line}-{chunk.end_line}"
    )
    print("Content:")
    print(chunk.content)