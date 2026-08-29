from app.services.embedding_service import EmbeddingService


service = EmbeddingService()

text = """
def delete_user(self, user_id):
    return True
"""

embedding = service.embed(text)

print(f"Embedding dimension: {len(embedding)}")

print("First 10 values:")

for value in embedding[:10]:
    print(value)

print(
    "\nAll values are floats:",
    all(isinstance(value, float) for value in embedding),
)