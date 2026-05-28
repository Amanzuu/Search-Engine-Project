# SPDX-License-Identifier: AGPL-3.0-or-later
"""MongoDB engine for local document search."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from urllib.parse import quote

from bson import ObjectId
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from searx.result_types import EngineResults

logger = logging.getLogger(__name__)

engine_type = "offline"

host = "host.docker.internal"
port = 27017
database = "searchdb"
collection = "documents"
key = "content"
shortcut = "mdb"
paging = False
exact_match_only = False
limit = 10

# Automatically search other collections in the same database as they appear.
auto_discover_collections = True

_client: MongoClient | None = None
_db = None

_MATCH_CLEANUP_RE = re.compile(r"[^\w]+", re.UNICODE)
_WHITESPACE_RE = re.compile(r"\s+", re.UNICODE)

_TITLE_FIELD_HINTS = ("title", "headline", "subject", "name")
_CONTENT_FIELD_HINTS = ("content", "text", "body", "description", "article", "summary")
_CITY_FIELD_HINTS = ("city", "location", "place", "district", "area")
_URL_FIELD_HINTS = ("url", "link", "source_url", "sourceurl", "source")


def init(engine_settings) -> bool:
    return _ensure_db() is not None


def _ensure_db():
    global _client, _db

    if _db is not None:
        return _db

    if not database:
        logger.error("MongoDB engine config is incomplete: missing database.")
        return None

    _client = MongoClient(f"mongodb://{host}:{port}/")
    _db = _client[database]
    return _db


def get_document(collection_name: str, doc_id: str) -> dict[str, object] | None:
    db = _ensure_db()
    if db is None:
        return None

    collection_obj = db[collection_name]

    try:
        document = collection_obj.find_one({"_id": ObjectId(doc_id)})
        if document is not None:
            return document
    except Exception:
        pass

    for document in collection_obj.find({}):
        if str(document.get("_id")) == doc_id:
            return document

    return None


def _normalize_for_match(value: object) -> str:
    text = str(value).casefold()
    text = _MATCH_CLEANUP_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def _query_tokens(query: str) -> list[str]:
    return [token for token in _normalize_for_match(query).split(" ") if token]


def _field_role(field_name: str) -> str:
    normalized = field_name.casefold()

    if any(hint in normalized for hint in _TITLE_FIELD_HINTS):
        return "title"
    if any(hint in normalized for hint in _CONTENT_FIELD_HINTS):
        return "content"
    if any(hint in normalized for hint in _CITY_FIELD_HINTS):
        return "city"
    if any(hint in normalized for hint in _URL_FIELD_HINTS):
        return "url"
    return "other"


def _field_weight(field_name: str) -> float:
    role = _field_role(field_name)
    if role == "title":
        return 3.5
    if role == "content":
        return 1.0
    if role == "city":
        return 0.45
    if role == "url":
        return 0.05
    return 0.2


def _field_score(query: str, text: object, field_name: str) -> float:
    if text is None:
        return 0.0

    raw_text = str(text).strip()
    if not raw_text:
        return 0.0

    normalized_query = _normalize_for_match(query)
    normalized_text = _normalize_for_match(raw_text)
    if not normalized_query or not normalized_text:
        return 0.0

    tokens = _query_tokens(query)
    weight = _field_weight(field_name)
    score = 0.0

    if normalized_text == normalized_query:
        score += 1000.0 * weight
    elif normalized_query in normalized_text:
        score += 500.0 * weight

    if tokens:
        hit_count = sum(1 for token in tokens if f" {token} " in f" {normalized_text} ")
        score += hit_count * 100.0 * weight
        if len(tokens) > 1 and hit_count == len(tokens):
            score += 250.0 * weight

    return score


def _document_score(query: str, document: dict[str, object]) -> float:
    score = 0.0
    for field_name, value in document.items():
        if field_name == "_id":
            continue
        if isinstance(value, str):
            score += _field_score(query, value, field_name)
        elif isinstance(value, Iterable) and not isinstance(value, (bytes, bytearray, str, dict)):
            for item in value:
                if isinstance(item, str):
                    score += _field_score(query, item, field_name)
    return score


def _pick_first_text(document: dict[str, object], preferred_names: tuple[str, ...], fallback: str = "") -> str:
    preferred = {name.casefold() for name in preferred_names}
    for field_name in document:
        if field_name.casefold() in preferred:
            value = document.get(field_name)
            if value is not None and str(value).strip():
                return str(value).strip()
    return fallback


def _pick_best_title(document: dict[str, object]) -> str:
    title = _pick_first_text(document, ("Title", "title", "headline", "name"))
    if title:
        return title

    city = _pick_first_text(document, ("City", "city"))
    if city:
        return city

    for field_name, value in document.items():
        if field_name == "_id" or not isinstance(value, str):
            continue
        if value.strip():
            return value.strip()

    return "No Title"


def _pick_best_content(document: dict[str, object]) -> str:
    content = _pick_first_text(document, ("Text", "text", "content", "body", "description", "summary"))
    if content:
        return content[:500]

    extras: list[str] = []
    for field_name, value in document.items():
        if field_name == "_id" or isinstance(value, (dict, list, tuple, set)):
            continue
        if isinstance(value, str):
            cleaned = value.strip()
            if cleaned and cleaned not in extras:
                extras.append(cleaned)
    return " ".join(extras)[:500]


def _pick_url(document: dict[str, object], collection_name: str) -> str:
    url = _pick_first_text(document, ("url", "URL", "link", "Link", "source_url", "sourceUrl", "source"))
    if url:
        return url

    doc_id = str(document.get("_id", "unknown"))
    return f"http://127.0.0.1:8080/mongo/{quote(collection_name)}/{quote(doc_id)}"


def _iter_collection_names() -> list[str]:
    if _db is None:
        return []

    names: list[str] = []
    seen: set[str] = set()

    if collection:
        names.append(collection)
        seen.add(collection)

    if auto_discover_collections:
        try:
            for name in _db.list_collection_names():
                if name not in seen:
                    names.append(name)
                    seen.add(name)
        except Exception:
            logger.exception("Failed to list MongoDB collections")

    return names


def search(query, params) -> EngineResults:
    db = _ensure_db()
    if db is None:
        raise RuntimeError("MongoDB engine was not initialized")

    results = EngineResults()

    try:
        normalized_query = _normalize_for_match(query)
        if not normalized_query:
            return results

        ranked_results: list[dict[str, object]] = []
        seen_ids: set[tuple[str, object]] = set()

        for collection_name in _iter_collection_names():
            cursor = db[collection_name].find({})
            for document in cursor:
                doc_id = document.get("_id")
                dedupe_key = (collection_name, doc_id)
                if dedupe_key in seen_ids:
                    continue

                score = _document_score(query, document)
                if exact_match_only and score <= 0:
                    continue
                if score <= 0:
                    continue

                seen_ids.add(dedupe_key)
                ranked_results.append(
                    {
                        "score": score,
                        "title": _pick_best_title(document),
                        "content": _pick_best_content(document),
                        "url": _pick_url(document, collection_name),
                    }
                )

        ranked_results.sort(
            key=lambda item: (
                -float(item["score"]),
                len(str(item["title"])),
                str(item["title"]).casefold(),
                str(item["url"]),
            )
        )

        for item in ranked_results[:limit]:
            results.add(
                results.types.LegacyResult(
                    title=str(item["title"]),
                    content=str(item["content"]),
                    url=str(item["url"]),
                    score=float(item["score"]),
                )
            )

        return results

    except PyMongoError:
        logger.exception("MongoDB query failed")
        return results
    except Exception:
        logger.exception("Unexpected MongoDB engine error")
        return results
