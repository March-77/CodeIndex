from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import litellm
from fastapi import UploadFile


BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / ".codeindex"
UPLOADS_DIR = DATA_DIR / "uploads"
WORKSPACES_DIR = DATA_DIR / "pageindex_workspaces"
REGISTRY_PATH = DATA_DIR / "documents.json"
VENDOR_PAGEINDEX_PATH = BASE_DIR / ".vendor" / "PageIndex"

if str(VENDOR_PAGEINDEX_PATH) not in sys.path:
    sys.path.insert(0, str(VENDOR_PAGEINDEX_PATH))

from pageindex.client import PageIndexClient  # pylint: disable=wrong-import-position


def normalize_litellm_model(model: str) -> str:
    cleaned = (model or "").strip()
    if not cleaned:
        return ""

    known_prefixes = (
        "anthropic/",
        "azure/",
        "bedrock/",
        "cohere/",
        "deepseek/",
        "gemini/",
        "groq/",
        "huggingface/",
        "litellm/",
        "mistral/",
        "novita/",
        "ollama/",
        "openai/",
        "openrouter/",
        "vertex_ai/",
        "vercel_ai_gateway/",
        "xai/",
    )
    if cleaned.startswith(known_prefixes):
        return cleaned
    return f"openai/{cleaned}"


DASHSCOPE_COMPAT_BASE_URL = os.getenv(
    "DASHSCOPE_BASE_URL",
    "https://dashscope.aliyuncs.com/compatible-mode/v1",
).strip()
DEFAULT_MODEL = normalize_litellm_model(os.getenv("CODEINDEX_LLM_MODEL", "qwen-plus"))
INDEX_MODEL = normalize_litellm_model(os.getenv("CODEINDEX_INDEX_MODEL", DEFAULT_MODEL))
SEARCH_MODEL = normalize_litellm_model(os.getenv("CODEINDEX_SEARCH_MODEL", DEFAULT_MODEL))
ANSWER_MODEL = normalize_litellm_model(os.getenv("CODEINDEX_CHAT_MODEL", SEARCH_MODEL))

SUPPORTED_EXTENSIONS = {
    ".pdf": "pdf",
    ".md": "md",
    ".markdown": "md",
}

MAX_CONTEXTS = int(os.getenv("CODEINDEX_MAX_CONTEXTS", "6"))
MAX_CONTEXT_CHARS = int(os.getenv("CODEINDEX_MAX_CONTEXT_CHARS", "6000"))
MAX_SUMMARY_CHARS = int(os.getenv("CODEINDEX_MAX_SUMMARY_CHARS", "220"))
MAX_TREE_DEPTH = int(os.getenv("CODEINDEX_MAX_TREE_DEPTH", "3"))

if not os.getenv("OPENAI_API_KEY") and os.getenv("DASHSCOPE_API_KEY"):
    os.environ["OPENAI_API_KEY"] = os.getenv("DASHSCOPE_API_KEY")

if not os.getenv("OPENAI_API_BASE"):
    os.environ["OPENAI_API_BASE"] = DASHSCOPE_COMPAT_BASE_URL

if not os.getenv("OPENAI_BASE_URL"):
    os.environ["OPENAI_BASE_URL"] = DASHSCOPE_COMPAT_BASE_URL

litellm.drop_params = True


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def strip_litellm_prefix(model: str) -> str:
    return (model or "").removeprefix("litellm/")


def llm_completion(prompt: str, model: str) -> str:
    response = litellm.completion(
        model=strip_litellm_prefix(model),
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
    )
    return response.choices[0].message.content or ""


def extract_json_object(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    if cleaned.startswith("```json"):
        cleaned = cleaned[7:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    cleaned = cleaned.strip()

    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            return {}
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}


def sanitize_filename(name: str) -> str:
    normalized = Path(name or "document").name
    normalized = re.sub(r"[^\w.\- ]+", "_", normalized, flags=re.UNICODE).strip()
    return normalized or "document"


def truncate_text(text: str, limit: int) -> str:
    cleaned = (text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    return f"{cleaned[: limit - 3].rstrip()}..."


def format_page_range(start: int | None, end: int | None) -> str | None:
    if not start:
        return None
    if not end or end <= start:
        return str(start)
    return f"{start}-{end}"


def format_page_locator(start: int | None, end: int | None) -> str:
    page_range = format_page_range(start, end)
    if not page_range:
        return "page unknown"
    return f"p.{page_range}"


def dedupe_nodes(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for node in nodes:
        node_id = str(node.get("node_id", ""))
        if not node_id or node_id in seen:
            continue
        seen.add(node_id)
        unique.append(node)
    return unique


def rank_nodes_by_keyword(question: str, nodes: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    tokens = [token.lower() for token in re.findall(r"[A-Za-z0-9_]{2,}", question or "")]
    if not tokens:
        return nodes[:limit]

    scored: list[tuple[int, dict[str, Any]]] = []
    for node in nodes:
        haystack = " ".join(
            [
                str(node.get("title", "")),
                str(node.get("summary", "")),
                str(node.get("text", "")),
            ]
        ).lower()
        score = sum(1 for token in tokens if token in haystack)
        scored.append((score, node))

    ranked = [node for score, node in sorted(scored, key=lambda item: item[0], reverse=True) if score > 0]
    return ranked[:limit] if ranked else nodes[:limit]


class DocumentRagService:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._ensure_runtime_dirs()

    def _ensure_runtime_dirs(self) -> None:
        for path in (DATA_DIR, UPLOADS_DIR, WORKSPACES_DIR):
            path.mkdir(parents=True, exist_ok=True)

    def _ensure_openai_key(self) -> None:
        if not os.getenv("OPENAI_API_KEY"):
            raise ValueError("Missing OPENAI_API_KEY or DASHSCOPE_API_KEY. PageIndex needs an LLM API key.")

    def _read_registry(self) -> dict[str, dict[str, Any]]:
        if not REGISTRY_PATH.exists():
            return {}
        try:
            payload = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}

    def _write_registry(self, registry: dict[str, dict[str, Any]]) -> None:
        REGISTRY_PATH.write_text(
            json.dumps(registry, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _summarize_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "doc_id": entry["doc_id"],
            "original_name": entry["original_name"],
            "doc_name": entry.get("doc_name") or Path(entry["original_name"]).stem,
            "doc_description": entry.get("doc_description", ""),
            "kind": entry["kind"],
            "status": entry.get("status", "completed"),
            "file_size": entry.get("file_size", 0),
            "page_count": entry.get("page_count"),
            "line_count": entry.get("line_count"),
            "indexed_at": entry["indexed_at"],
        }

    def list_documents(self) -> list[dict[str, Any]]:
        with self._lock:
            registry = self._read_registry()

        entries = [self._summarize_entry(entry) for entry in registry.values()]
        return sorted(entries, key=lambda item: item["indexed_at"], reverse=True)

    def _store_upload(self, file: UploadFile, document_id: str) -> tuple[Path, int, str, str]:
        original_name = sanitize_filename(file.filename or "document")
        suffix = Path(original_name).suffix.lower()
        mode = SUPPORTED_EXTENSIONS.get(suffix)
        if not mode:
            raise ValueError("Only PDF and Markdown files are supported right now.")

        upload_dir = UPLOADS_DIR / document_id
        upload_dir.mkdir(parents=True, exist_ok=True)

        stored_path = upload_dir / original_name
        file.file.seek(0)
        with stored_path.open("wb") as handle:
            shutil.copyfileobj(file.file, handle)

        file_size = stored_path.stat().st_size
        if file_size <= 0:
            raise ValueError("Uploaded file is empty.")

        return stored_path, file_size, mode, original_name

    def upload_document(self, file: UploadFile) -> dict[str, Any]:
        if not file.filename:
            raise ValueError("Please choose a document before uploading.")

        self._ensure_openai_key()
        document_id = str(uuid.uuid4())
        stored_path: Path | None = None
        workspace_path = WORKSPACES_DIR / document_id

        try:
            stored_path, file_size, mode, original_name = self._store_upload(file, document_id)
            workspace_path.mkdir(parents=True, exist_ok=True)

            client = PageIndexClient(
                workspace=str(workspace_path),
                model=INDEX_MODEL,
                retrieve_model=SEARCH_MODEL,
            )
            pageindex_doc_id = client.index(str(stored_path), mode=mode)
            meta = client.documents.get(pageindex_doc_id, {})

            entry = {
                "doc_id": document_id,
                "pageindex_doc_id": pageindex_doc_id,
                "original_name": original_name,
                "stored_path": str(stored_path.resolve()),
                "workspace_path": str(workspace_path.resolve()),
                "kind": mode,
                "doc_name": meta.get("doc_name") or Path(original_name).stem,
                "doc_description": meta.get("doc_description", ""),
                "page_count": meta.get("page_count"),
                "line_count": meta.get("line_count"),
                "file_size": file_size,
                "status": "completed",
                "index_model": client.model,
                "search_model": client.retrieve_model,
                "indexed_at": utc_now_iso(),
            }

            with self._lock:
                registry = self._read_registry()
                registry[document_id] = entry
                self._write_registry(registry)

            return self._summarize_entry(entry)
        except Exception:
            if stored_path and stored_path.parent.exists():
                shutil.rmtree(stored_path.parent, ignore_errors=True)
            if workspace_path.exists():
                shutil.rmtree(workspace_path, ignore_errors=True)
            raise
        finally:
            file.file.close()

    def delete_document(self, document_id: str) -> dict[str, Any]:
        with self._lock:
            registry = self._read_registry()
            entry = registry.pop(document_id, None)
            if not entry:
                raise ValueError(f"Document not found: {document_id}")
            self._write_registry(registry)

        stored_path = Path(entry["stored_path"])
        workspace_path = Path(entry["workspace_path"])
        if stored_path.parent.exists():
            shutil.rmtree(stored_path.parent, ignore_errors=True)
        if workspace_path.exists():
            shutil.rmtree(workspace_path, ignore_errors=True)

        return {"deleted_id": document_id}

    def _conversation_context(self, messages: list[Any], question: str) -> str:
        recent_messages = messages[-6:]
        lines: list[str] = []

        for message in recent_messages:
            role = str(getattr(message, "role", "")).upper()
            content = str(getattr(message, "content", "")).strip()
            if role and content:
                lines.append(f"{role}: {content}")

        normalized_question = question.strip()
        if not lines or lines[-1] != f"USER: {normalized_question}":
            lines.append(f"USER: {normalized_question}")
        return "\n".join(lines)

    def _load_document_bundle(self, entry: dict[str, Any]) -> dict[str, Any]:
        workspace_path = Path(entry["workspace_path"])
        indexed_path = workspace_path / f"{entry['pageindex_doc_id']}.json"
        if not indexed_path.exists():
            raise RuntimeError(f"Indexed PageIndex document is missing: {indexed_path}")

        with indexed_path.open("r", encoding="utf-8") as handle:
            indexed_doc = json.load(handle)

        client = PageIndexClient(
            workspace=str(workspace_path),
            model=entry.get("index_model") or INDEX_MODEL,
            retrieve_model=entry.get("search_model") or SEARCH_MODEL,
        )

        return {
            **entry,
            "structure": indexed_doc.get("structure", []),
            "client": client,
        }

    def _select_documents(self, documents: list[dict[str, Any]], conversation: str) -> list[dict[str, Any]]:
        if len(documents) <= 1:
            return documents

        payload = [
            {
                "doc_id": document["doc_id"],
                "document_name": document["original_name"],
                "kind": document["kind"],
                "page_count": document.get("page_count"),
                "line_count": document.get("line_count"),
                "description": document.get("doc_description", ""),
            }
            for document in documents
        ]

        prompt = f"""
You are selecting the most relevant uploaded documents for a user question.
Choose up to 3 document ids.

Conversation:
{conversation}

Documents:
{json.dumps(payload, ensure_ascii=False, indent=2)}

Return JSON only:
{{
  "selected_doc_ids": ["doc-id-1", "doc-id-2"]
}}
"""

        raw = llm_completion(prompt, ANSWER_MODEL or documents[0]["search_model"])
        parsed = extract_json_object(raw)
        selected_ids = set(parsed.get("selected_doc_ids", []))
        if not selected_ids:
            return documents[:3]

        selected = [document for document in documents if document["doc_id"] in selected_ids]
        return selected or documents[:3]

    def _simplify_nodes(self, nodes: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
        simplified: list[dict[str, Any]] = []
        for node in nodes:
            item = {
                "node_id": str(node.get("node_id", "")),
                "title": str(node.get("title", "")),
                "summary": truncate_text(str(node.get("summary", "")), MAX_SUMMARY_CHARS),
                "child_count": len(node.get("nodes") or []),
            }
            if kind == "pdf":
                item["start_index"] = node.get("start_index")
                item["end_index"] = node.get("end_index")
            else:
                item["line_num"] = node.get("line_num")
            simplified.append(item)
        return simplified

    def _pick_nodes_from_level(
        self,
        document: dict[str, Any],
        nodes: list[dict[str, Any]],
        conversation: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        if not nodes:
            return []

        prompt = f"""
You are navigating a PageIndex tree for one uploaded document.
Select the node_ids that are most likely to help answer the user.

Rules:
- Prefer the most specific sections possible.
- Pick up to {limit} node_ids.
- If a parent section is too broad and child sections look better, prefer the children.
- Return JSON only.

Document: {document["original_name"]}
Kind: {document["kind"]}
Conversation:
{conversation}

Candidate nodes:
{json.dumps(self._simplify_nodes(nodes, document["kind"]), ensure_ascii=False, indent=2)}

Return:
{{
  "node_ids": ["0003", "0008"]
}}
"""

        raw = llm_completion(prompt, document.get("search_model") or SEARCH_MODEL)
        parsed = extract_json_object(raw)
        selected_ids = [str(node_id) for node_id in parsed.get("node_ids", [])]
        node_map = {str(node.get("node_id", "")): node for node in nodes}
        selected = [node_map[node_id] for node_id in selected_ids if node_id in node_map]
        if selected:
            return selected[:limit]
        return rank_nodes_by_keyword(conversation, nodes, limit)

    def _tree_search_document(
        self,
        document: dict[str, Any],
        conversation: str,
        nodes: list[dict[str, Any]] | None = None,
        depth: int = 0,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        current_nodes = nodes or document["structure"]
        if not current_nodes or limit <= 0:
            return []

        selected = self._pick_nodes_from_level(document, current_nodes, conversation, limit)
        results: list[dict[str, Any]] = []

        for node in selected:
            children = node.get("nodes") or []
            if children and depth < MAX_TREE_DEPTH:
                child_hits = self._tree_search_document(
                    document,
                    conversation,
                    nodes=children,
                    depth=depth + 1,
                    limit=limit - len(results),
                )
                if child_hits:
                    results.extend(child_hits)
                else:
                    results.append(node)
            else:
                results.append(node)

            if len(results) >= limit:
                break

        return dedupe_nodes(results)[:limit]

    def _fetch_pdf_context(self, document: dict[str, Any], node: dict[str, Any]) -> dict[str, Any] | None:
        start_index = int(node.get("start_index") or 0)
        end_index = int(node.get("end_index") or start_index or 0)
        if start_index <= 0:
            return None

        page_range = format_page_range(start_index, end_index) or str(start_index)
        raw = document["client"].get_page_content(document["pageindex_doc_id"], page_range)
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and parsed.get("error"):
            return None

        page_blocks: list[str] = []
        retrieved_pages: list[int] = []
        for item in parsed:
            page = item.get("page")
            content = str(item.get("content", "")).strip()
            if not page or not content:
                continue
            retrieved_pages.append(int(page))
            page_blocks.append(f"[Page {page}]\n{content}")

        text = "\n\n".join(page_blocks).strip()
        if not text:
            text = str(node.get("summary", "")).strip()
        if not text:
            return None

        actual_start = retrieved_pages[0] if retrieved_pages else start_index
        actual_end = retrieved_pages[-1] if retrieved_pages else end_index
        return {
            "doc_id": document["doc_id"],
            "document_name": document["original_name"],
            "title": str(node.get("title", "Untitled section")),
            "node_id": str(node.get("node_id", "")),
            "locator": format_page_locator(actual_start, actual_end),
            "page_range": format_page_range(actual_start, actual_end),
            "line_number": None,
            "content": truncate_text(text, MAX_CONTEXT_CHARS),
        }

    def _fetch_markdown_context(self, document: dict[str, Any], node: dict[str, Any]) -> dict[str, Any] | None:
        line_number = node.get("line_num")
        text = str(node.get("text", "")).strip()

        if not text and line_number:
            raw = document["client"].get_page_content(document["pageindex_doc_id"], str(line_number))
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                text = "\n\n".join(str(item.get("content", "")).strip() for item in parsed if item.get("content"))

        if not text:
            text = str(node.get("summary", "")).strip()
        if not text:
            return None

        locator = f"line {line_number}" if line_number else "markdown section"
        return {
            "doc_id": document["doc_id"],
            "document_name": document["original_name"],
            "title": str(node.get("title", "Untitled section")),
            "node_id": str(node.get("node_id", "")),
            "locator": locator,
            "page_range": None,
            "line_number": int(line_number) if line_number else None,
            "content": truncate_text(text, MAX_CONTEXT_CHARS),
        }

    def _build_contexts(self, documents: list[dict[str, Any]], conversation: str) -> list[dict[str, Any]]:
        contexts: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()

        for document in documents:
            nodes = self._tree_search_document(document, conversation, limit=3)
            for node in nodes:
                key = (document["doc_id"], str(node.get("node_id", "")))
                if key in seen:
                    continue

                context = (
                    self._fetch_pdf_context(document, node)
                    if document["kind"] == "pdf"
                    else self._fetch_markdown_context(document, node)
                )
                if not context:
                    continue

                seen.add(key)
                contexts.append(context)
                if len(contexts) >= MAX_CONTEXTS:
                    return contexts

        return contexts

    def _answer_question(self, contexts: list[dict[str, Any]], conversation: str, model: str) -> str:
        rendered_contexts: list[str] = []
        for index, context in enumerate(contexts, start=1):
            rendered_contexts.extend(
                [
                    f"### Context {index}",
                    f"Document: {context['document_name']}",
                    f"Locator: {context['locator']}",
                    f"Section: {context['title']}",
                    "```text",
                    context["content"],
                    "```",
                    "",
                ]
            )

        prompt = f"""
You are a document QA assistant working over PageIndex-retrieved evidence.
Answer in the same language as the latest user question.
Use only the retrieved context below.
If the evidence is incomplete, say that clearly.
When citing evidence, use inline citations like [document | locator].

Conversation:
{conversation}

Retrieved context:
{chr(10).join(rendered_contexts)}

Give a concise Markdown answer.
"""

        answer = llm_completion(prompt, model).strip()
        if not answer:
            raise RuntimeError("The answer model returned an empty response.")
        return answer

    def search(self, request: Any) -> dict[str, Any]:
        question = str(getattr(request, "question", "")).strip()
        if not question:
            raise ValueError("Question cannot be empty.")

        self._ensure_openai_key()
        doc_ids = list(getattr(request, "doc_ids", []) or [])
        messages = list(getattr(request, "messages", []) or [])

        with self._lock:
            registry = self._read_registry()

        if not registry:
            raise ValueError("No indexed documents yet. Upload a document first.")

        if doc_ids:
            selected_entries = [registry[doc_id] for doc_id in doc_ids if doc_id in registry]
        else:
            selected_entries = list(registry.values())

        if not selected_entries:
            raise ValueError("No valid documents were selected for search.")

        documents = [self._load_document_bundle(entry) for entry in selected_entries]
        conversation = self._conversation_context(messages, question)
        narrowed_documents = self._select_documents(documents, conversation)
        contexts = self._build_contexts(narrowed_documents, conversation)

        if not contexts:
            raise RuntimeError("PageIndex could not find useful context for this question.")

        answer = self._answer_question(contexts, conversation, ANSWER_MODEL or narrowed_documents[0]["search_model"])
        sources = [
            {
                "doc_id": context["doc_id"],
                "document_name": context["document_name"],
                "title": context["title"],
                "node_id": context["node_id"],
                "locator": context["locator"],
                "page_range": context["page_range"],
                "line_number": context["line_number"],
            }
            for context in contexts
        ]

        return {
            "answer": answer,
            "sources": sources,
            "searched_documents": [document["original_name"] for document in narrowed_documents],
        }


document_rag_service = DocumentRagService()
