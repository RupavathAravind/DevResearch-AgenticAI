from pathlib import Path

from app.services.source_reader import SourceReader


repository_path = Path(
    "../.devresearch/workspaces/project_2000/repository"
)

reader = SourceReader()

result = reader.read(
    repository_path,
    "README",
)

print("Path:")
print(result.path)

print("\nContent:")
print(result.content)

print("\nLine count:")
print(result.line_count)

print("\nTruncated:")
print(result.truncated)