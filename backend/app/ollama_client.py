"""Ollama integration — embeddings and chat with local LLM."""

import json
import logging
import os
from pathlib import Path

import ollama as _ollama
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

logger = logging.getLogger("tousmeslikes")

# Defaults fit well under 10 GB of RAM. Mistral answered more faithfully than
# qwen2.5:7b in tests on French questions. Changing the embedding
# model rebuilds the semantic index at the next startup.
EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "bge-m3")
CHAT_MODEL = os.getenv("OLLAMA_CHAT_MODEL", "mistral")
# Same context size for every chat call: a different num_ctx makes Ollama
# reload the model. The default (2048) silently truncates a 15-item context.
CHAT_OPTIONS = {"num_ctx": 8192}


def is_ollama_available() -> bool:
    """Check if Ollama server is reachable."""
    try:
        _ollama.list()
        return True
    except Exception:
        return False


def list_models() -> list[str]:
    """List available Ollama models."""
    try:
        response = _ollama.list()
        return [m.model for m in response.models]
    except Exception:
        return []


def has_model(model_name: str) -> bool:
    """Check if a specific model is pulled."""
    models = list_models()
    return any(model_name in m for m in models)


def get_embeddings(texts: list[str], model: str = EMBED_MODEL) -> list[list[float]]:
    """Get embeddings for a batch of texts using Ollama."""
    # Truncate very long texts to avoid timeouts
    truncated = [t[:2000] for t in texts]
    response = _ollama.embed(model=model, input=truncated)
    return list(response.embeddings)


def chat(query: str, context: str, system_prompt: str | None = None, model: str | None = None) -> str:
    """Chat with RAG context."""
    model = model or CHAT_MODEL
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})

    messages.append({
        "role": "user",
        # Small models follow rules best when they sit right next to the
        # question, after the context.
        "content": f"""Voici des contenus issus de mes likes, bookmarks et posts :

---
{context}
---

Ma question : {query}

Consignes pour ta réponse :
- Utilise uniquement les contenus ci-dessus. N'ajoute aucun lieu, nom, fait ou conseil qui n'y figure pas, même s'il te semble évident.
- Ignore les contenus sans rapport avec la question.
- Pour chaque contenu utile, écris une puce qui dit ce qu'il montre et pourquoi il répond à la question, suivie de son numéro entre crochets, par exemple [3].
- Si plusieurs contenus parlent de la même chose, regroupe-les dans une puce avec tous leurs numéros, par exemple [1][4].
- Commence par une phrase d'introduction courte, sans conclusion générale."""
    })

    response = _ollama.chat(model=model, messages=messages, options=CHAT_OPTIONS)
    return response.message.content


QUERY_REWRITE_PROMPT = """Tu transformes une question posée sur une collection de likes, bookmarks et posts sauvegardés en termes de recherche.
Ignore la formulation ("j'ai une proche qui", "est-ce que", "d'après mes likes"...) et ne garde que le SUJET recherché.
Réponds uniquement en JSON : {"subject": [...], "keywords": [...], "topic": "..."}
- subject : 1 à 4 mots qui désignent le sujet lui-même, avec sa traduction en anglais (ex. pour le Japon : "Japon", "Japan", "japonais", "Japanese").
- keywords : 8 à 20 mots-clés courts (1 ou 2 mots) très liés au sujet qui apparaîtraient littéralement dans les contenus pertinents : noms propres (villes, lieux, personnes, œuvres), synonymes. Pas de mots génériques comme "attractions", "sites", "tourisme".
- topic : une courte phrase descriptive du sujet, en français et en anglais."""


def rewrite_query(query: str, model: str | None = None) -> dict:
    """Turn a conversational question into search keywords and a topic phrase.

    Returns {"subject": [...], "keywords": [...], "topic": str}; raises on
    LLM or parse failure.
    """
    response = _ollama.chat(
        model=model or CHAT_MODEL,
        messages=[
            {"role": "system", "content": QUERY_REWRITE_PROMPT},
            {"role": "user", "content": query},
        ],
        format="json",
        options={**CHAT_OPTIONS, "temperature": 0},
    )
    data = json.loads(response.message.content)

    def terms(key, limit):
        values = data.get(key) or []
        if isinstance(values, str):
            values = [values]
        return [str(v).strip() for v in values if str(v).strip()][:limit]

    return {
        "subject": terms("subject", 6),
        "keywords": terms("keywords", 20),
        "topic": str(data.get("topic", "")).strip(),
    }


RAG_SYSTEM_PROMPT = """Tu es un assistant personnel qui m'aide à retrouver et comprendre les contenus que j'ai likés, bookmarkés ou tweetés sur les réseaux sociaux.

Règles :
- Réponds en français sauf si la question est en anglais
- Base-toi uniquement sur le contexte fourni
- Si tu ne trouves pas la réponse dans le contexte, dis-le clairement
- Chaque contenu du contexte est numéroté [1], [2]… : cite le numéro entre crochets après chaque contenu que tu mentionnes
- Ne mentionne que des contenus présents dans le contexte, et n'invente jamais de lien, d'auteur ni de sujet
- Sois concis et direct"""
