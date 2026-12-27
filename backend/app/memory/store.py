"""Incident memory (RAG) with two interchangeable backends.

* ``local``  - JSON vector store in ``data/incident_memory.json``. No extra
               dependencies, persists across restarts, good for a single node.
* ``chroma`` - ChromaDB (embedded persistent client, or a remote server when
               ``CHROMA_HOST`` is set). Enabled with ``MEMORY_BACKEND=chroma``
               after ``pip install -r requirements-optional.txt``.

Both expose the same tiny surface: ``search``, ``add``, ``all``.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from ..core.config import Settings, get_settings
from ..tools.log_parser import compute_fingerprint
from .embeddings import HashingEmbedder, cosine_similarity

logger = logging.getLogger(__name__)

_DOCUMENT_FIELDS = ("summary", "service", "exception_type", "file", "category", "root_cause")


def _apply_signature(record: dict[str, Any]) -> dict[str, Any]:
    """Seed records carry a ``signature`` block; derive the fingerprint from it so
    historical incidents match live ones through the same hashing pipeline."""

    signature = record.pop("signature", None)
    if isinstance(signature, dict) and not record.get("fingerprint"):
        record["fingerprint"] = compute_fingerprint(
            str(signature.get("exception_type", "")),
            signature.get("file"),
            signature.get("function"),
            signature.get("message"),
        )
    return record


@runtime_checkable
class IncidentMemory(Protocol):
    def search(
        self, query: str, *, k: int = 3, fingerprint: str | None = None
    ) -> list[dict[str, Any]]: ...
    def add(self, record: dict[str, Any]) -> str: ...
    def all(self) -> list[dict[str, Any]]: ...


def _document(record: dict[str, Any]) -> str:
    return " ".join(str(record.get(field) or "") for field in _DOCUMENT_FIELDS).strip()


class LocalJsonMemory:
    """Cosine-similarity store over a JSON file, seeded on first use."""

    def __init__(
        self,
        path: Path,
        seed_file: Path | None = None,
        embedder: HashingEmbedder | None = None,
    ) -> None:
        self._path = Path(path)
        self._embedder = embedder or HashingEmbedder()
        self._records: list[dict[str, Any]] = []
        self._vectors: list[list[float]] = []
        self._load(seed_file)

    # -- persistence ------------------------------------------------------
    def _load(self, seed_file: Path | None) -> None:
        if self._path.exists():
            try:
                payload = json.loads(self._path.read_text(encoding="utf-8"))
                self._records = list(payload.get("records", []))
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning(
                    "Incident memory at %s is unreadable (%s); starting empty", self._path, exc
                )
                self._records = []
        elif seed_file and seed_file.exists():
            try:
                self._records = json.loads(seed_file.read_text(encoding="utf-8"))
                for record in self._records:
                    record.setdefault("source", "seed")
                    _apply_signature(record)
                self._persist()
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("Could not load seed incidents from %s: %s", seed_file, exc)
                self._records = []
        self._vectors = [self._embedder.embed(_document(record)) for record in self._records]

    def _persist(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"updated_at": datetime.now(UTC).isoformat(), "records": self._records}
        self._path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    # -- api --------------------------------------------------------------
    def add(self, record: dict[str, Any]) -> str:
        record = dict(record)
        record.setdefault("id", f"INC-{uuid.uuid4().hex[:6].upper()}")
        record.setdefault("occurred_at", datetime.now(UTC).isoformat())
        record.setdefault("source", "agent")
        self._records.append(record)
        self._vectors.append(self._embedder.embed(_document(record)))
        self._persist()
        return str(record["id"])

    def all(self) -> list[dict[str, Any]]:
        return list(self._records)

    def search(
        self, query: str, *, k: int = 3, fingerprint: str | None = None
    ) -> list[dict[str, Any]]:
        if not self._records:
            return []
        query_vector = self._embedder.embed(query)
        scored: list[dict[str, Any]] = []
        for record, vector in zip(self._records, self._vectors, strict=True):
            similarity = cosine_similarity(query_vector, vector)
            fingerprint_match = bool(fingerprint) and record.get("fingerprint") == fingerprint
            if fingerprint_match:
                # An identical normalised signature is the strongest possible signal.
                similarity = max(similarity, 0.99)
            scored.append(
                {**record, "score": round(similarity, 4), "fingerprint_match": fingerprint_match}
            )
        scored.sort(key=lambda item: item["score"], reverse=True)
        return [item for item in scored[:k] if item["score"] > 0.05]


class ChromaMemory:
    """ChromaDB-backed store (persistent local client or remote server)."""

    def __init__(self, settings: Settings, embedder: HashingEmbedder | None = None) -> None:
        import chromadb  # imported lazily: optional dependency

        self._embedder = embedder or HashingEmbedder()
        if settings.chroma_host:
            client = chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)
        else:
            client = chromadb.PersistentClient(path=str(settings.data_dir / "chroma"))
        self._collection = client.get_or_create_collection(name=settings.chroma_collection)
        self._seed(settings)

    def _seed(self, settings: Settings) -> None:
        if self._collection.count() or not settings.seed_file.exists():
            return
        try:
            records = json.loads(settings.seed_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Could not load seed incidents: %s", exc)
            return
        for record in records:
            self.add(_apply_signature({**record, "source": record.get("source", "seed")}))

    def add(self, record: dict[str, Any]) -> str:
        record = dict(record)
        record.setdefault("id", f"INC-{uuid.uuid4().hex[:6].upper()}")
        record.setdefault("occurred_at", datetime.now(UTC).isoformat())
        metadata = {
            key: (value if isinstance(value, (str, int, float, bool)) else json.dumps(value))
            for key, value in record.items()
            if value is not None
        }
        self._collection.upsert(
            ids=[str(record["id"])],
            embeddings=[self._embedder.embed(_document(record))],
            documents=[_document(record)],
            metadatas=[metadata],
        )
        return str(record["id"])

    def all(self) -> list[dict[str, Any]]:
        payload = self._collection.get(include=["metadatas"])
        return [dict(metadata or {}) for metadata in payload.get("metadatas", [])]

    def search(
        self, query: str, *, k: int = 3, fingerprint: str | None = None
    ) -> list[dict[str, Any]]:
        if not self._collection.count():
            return []
        result = self._collection.query(
            query_embeddings=[self._embedder.embed(query)],
            n_results=max(1, k),
            include=["metadatas", "distances"],
        )
        hits: list[dict[str, Any]] = []
        for metadata, distance in zip(result["metadatas"][0], result["distances"][0], strict=True):
            record = dict(metadata or {})
            similarity = max(0.0, 1.0 - float(distance))
            fingerprint_match = bool(fingerprint) and record.get("fingerprint") == fingerprint
            if fingerprint_match:
                similarity = max(similarity, 0.99)
            hits.append(
                {**record, "score": round(similarity, 4), "fingerprint_match": fingerprint_match}
            )
        return hits


def build_memory(settings: Settings | None = None) -> IncidentMemory:
    settings = settings or get_settings()
    if settings.memory_backend == "chroma":
        try:
            return ChromaMemory(settings)
        except ImportError:
            logger.warning(
                "MEMORY_BACKEND=chroma but chromadb is not installed "
                "(pip install -r requirements-optional.txt); using the local JSON store"
            )
        except Exception as exc:  # noqa: BLE001 - never block startup on the memory backend
            logger.warning("Chroma backend unavailable (%s); using the local JSON store", exc)
    return LocalJsonMemory(settings.memory_file, settings.seed_file)
