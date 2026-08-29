from sentence_transformers import SentenceTransformer


class EmbeddingService:
    """
    Generates vector embeddings for text using
    a local Sentence Transformer model.
    """

    MODEL_NAME = "all-MiniLM-L6-v2"
    DIMENSION = 384

    def __init__(self):
        self.model = SentenceTransformer(
            self.MODEL_NAME
        )

    def embed(self, text: str) -> list[float]:
        """
        Generate an embedding for a single piece of text.
        """

        if not text.strip():
            raise ValueError(
                "Cannot embed empty text."
            )

        embedding = self.model.encode(
            text,
            normalize_embeddings=True,
        )

        return embedding.tolist()

    def embed_many(
        self,
        texts: list[str],
    ) -> list[list[float]]:
        """
        Generate embeddings for multiple texts.
        """

        if not texts:
            return []

        if any(not text.strip() for text in texts):
            raise ValueError(
                "Cannot embed empty text."
            )

        embeddings = self.model.encode(
            texts,
            normalize_embeddings=True,
        )

        return embeddings.tolist()