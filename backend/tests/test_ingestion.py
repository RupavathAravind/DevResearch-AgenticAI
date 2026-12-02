from app.rag.embeddings import HashingEmbedder
from app.services.ingestion import ingest


class MemoryStore:
    def __init__(self):
        self.rows: list[tuple[str, str]] = []  # (path, hash)
        self.batches: list[int] = []

    def existing_hashes(self):
        return dict(self.rows)

    def delete_files(self, paths):
        self.rows = [r for r in self.rows if r[0] not in paths]

    def add(self, batch):
        self.batches.append(len(batch))
        self.rows += [(chunk.file_path, digest) for chunk, digest, _ in batch]


def run(repo, store, embedder=None, **options):
    return ingest(repo, store, embedder or HashingEmbedder(), None, **options)


def test_only_changes_are_processed(tmp_path):
    for name in "abc":
        (tmp_path / f"{name}.py").write_text(f"{name} = 1\n")
    store = MemoryStore()

    assert run(tmp_path, store).chunks_created == 3

    unchanged = run(tmp_path, store)
    assert (unchanged.files_unchanged, unchanged.chunks_created) == (3, 0)

    (tmp_path / "a.py").write_text("a = 2\n")
    (tmp_path / "b.py").unlink()
    (tmp_path / "d.py").write_text("d = 1\n")
    stats = run(tmp_path, store)

    assert (stats.files_indexed, stats.files_unchanged, stats.files_removed) == (2, 1, 1)
    assert sorted(path for path, _ in store.rows) == ["a.py", "c.py", "d.py"]


def test_emptied_file_loses_its_chunks(tmp_path):
    (tmp_path / "a.py").write_text("a = 1\n")
    store = MemoryStore()
    run(tmp_path, store)
    (tmp_path / "a.py").write_text("")
    run(tmp_path, store)

    assert store.rows == []


def test_new_embedding_model_reindexes_everything(tmp_path):
    class OtherEmbedder(HashingEmbedder):
        MODEL_NAME = "other"

    (tmp_path / "a.py").write_text("a = 1\n")
    store = MemoryStore()
    run(tmp_path, store)

    assert run(tmp_path, store, OtherEmbedder()).chunks_created == 1
    assert len(store.rows) == 1


def test_embedding_is_batched(tmp_path):
    for i in range(10):
        (tmp_path / f"f{i}.py").write_text("x = 1\n")
    store = MemoryStore()
    run(tmp_path, store, batch_size=4)

    assert store.batches == [4, 4, 2]
