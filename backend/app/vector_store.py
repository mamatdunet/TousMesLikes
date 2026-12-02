"""ChromaDB vector store with optional Ollama embeddings."""

import logging
import re
import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
from pathlib import Path

logger = logging.getLogger("tousmeslikes")

CHROMA_PATH = Path(__file__).parent.parent / "data" / "chroma"

_use_ollama = False
_ollama_ef = None
_collection_name = "items"


class OllamaEmbeddingFunction:
    """ChromaDB-compatible embedding function using Ollama."""

    def __init__(self, model: str = "nomic-embed-text"):
        self.model = model

    def __call__(self, input: list[str]) -> list[list[float]]:
        from .ollama_client import get_embeddings
        return get_embeddings(input, model=self.model)


def init_vector_store(use_ollama: bool = False, embed_model: str = "nomic-embed-text"):
    """Initialize the vector store, optionally with Ollama embeddings."""
    global _use_ollama, _ollama_ef, _collection_name
    _use_ollama = use_ollama
    if use_ollama:
        _ollama_ef = OllamaEmbeddingFunction(model=embed_model)
        _collection_name = _collection_name_for(embed_model)
        logger.info(f"[vector] Using Ollama embeddings ({embed_model}) in '{_collection_name}'")
    else:
        _ollama_ef = None
        _collection_name = "items"
        logger.info("[vector] Using default ChromaDB embeddings")


def _collection_name_for(embed_model: str) -> str:
    """One collection per embedding model: vectors from different models
    can't be compared, so switching models starts a fresh index."""
    if embed_model.split(":")[0] == "nomic-embed-text":
        return "items_ollama"  # name used before models were configurable
    slug = re.sub(r"[^a-zA-Z0-9_-]", "-", embed_model.split(":")[0])
    return f"items_{slug}"[:63]


def _client():
    CHROMA_PATH.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(CHROMA_PATH))


def clear_vector_store():
    """Drop every collection, whatever model built it."""
    client = _client()
    for collection in client.list_collections():
        name = collection if isinstance(collection, str) else collection.name
        client.delete_collection(name)


def get_collection():
    client = _client()

    kwargs = {
        "name": _collection_name,
        "metadata": {"hnsw:space": "cosine"},
    }
    if _ollama_ef:
        kwargs["embedding_function"] = _ollama_ef

    collection = client.get_or_create_collection(**kwargs)
    return collection


MIN_INDEXABLE_LETTERS = 30


def item_document(item: dict) -> str:
    """Text embedded for an item; many items repeat their title as content."""
    title = (item.get("title") or "").strip()
    content = (item.get("content") or "").strip()
    if not content or content == title:
        return title
    return f"{title} {content}".strip()


def is_indexable(document: str) -> bool:
    """Short texts (bare reactions, "[removed]" posts, "ahahah") carry no
    meaning but sit close to every short query, so they stay out of the
    semantic index. Keyword search still finds them."""
    return sum(c.isalpha() for c in document) >= MIN_INDEXABLE_LETTERS


def add_items_to_vector_store(items: list[dict]):
    """Add items to ChromaDB."""
    collection = get_collection()
    if not items:
        return

    ids = [str(item["id"]) for item in items]
    documents = [item_document(item) for item in items]
    metadatas = [
        {"platform": item.get("platform", ""), "type": item.get("type", "")}
        for item in items
    ]

    # Skip near-empty documents (bare reactions like "J'aime", "Haha", "<3"):
    # they carry no meaning and crowd the top of every short query.
    filtered = [
        (id_, doc, meta)
        for id_, doc, meta in zip(ids, documents, metadatas)
        if is_indexable(doc)
    ]
    if not filtered:
        return

    ids, documents, metadatas = zip(*filtered)

    # Batch in chunks of 50 (smaller batches for Ollama)
    batch_size = 50
    for i in range(0, len(ids), batch_size):
        collection.upsert(
            ids=list(ids[i:i + batch_size]),
            documents=list(documents[i:i + batch_size]),
            metadatas=list(metadatas[i:i + batch_size]),
        )


def semantic_search(query: str, n_results: int = 20, platform: str | None = None):
    """Search items by semantic similarity."""
    collection = get_collection()
    if collection.count() == 0:
        return []

    where = {"platform": platform} if platform else None
    results = collection.query(
        query_texts=[query],
        n_results=min(n_results, collection.count()),
        where=where,
    )

    return [
        {"id": int(id_), "distance": dist}
        for id_, dist in zip(results["ids"][0], results["distances"][0])
    ]
