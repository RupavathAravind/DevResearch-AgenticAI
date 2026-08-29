from app.tools.git import GitService


service = GitService()

repository_path = service.clone_repository(
    "https://github.com/octocat/Hello-World.git",
    project_id=2000,
)

print("Repository cloned to:")
print(repository_path)

commit_sha = service.get_commit_sha(repository_path)

print("Commit SHA:")
print(commit_sha)