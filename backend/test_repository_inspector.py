from pathlib import Path

from app.services.repository_inspector import RepositoryInspector


repository_path = Path(
    "../.devresearch/workspaces/project_2000/repository"
)

inspector = RepositoryInspector()

files = inspector.inspect(repository_path)

print(f"Found {len(files)} files")

for file in files:
    print(
        f"{file.path} | "
        f"{file.language} | "
        f"{file.file_type} | "
        f"{file.line_count} lines | "
        f"indexable={file.indexable}"
    )