from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"] = Field(..., description="Chat message role")
    content: str = Field(..., description="Chat message content")


class DocumentSummary(BaseModel):
    doc_id: str = Field(..., description="Application-level document id")
    original_name: str = Field(..., description="Uploaded file name")
    doc_name: str = Field(..., description="PageIndex document name")
    doc_description: str = Field("", description="PageIndex-generated document description")
    kind: Literal["pdf", "md"] = Field(..., description="Indexed document type")
    status: str = Field(..., description="Indexing status")
    file_size: int = Field(..., description="Uploaded file size in bytes")
    page_count: int | None = Field(None, description="Page count for PDFs")
    line_count: int | None = Field(None, description="Line count for Markdown documents")
    indexed_at: str = Field(..., description="UTC timestamp when indexing completed")


class DocumentListResponse(BaseModel):
    documents: list[DocumentSummary] = Field(default_factory=list)


class SearchRequest(BaseModel):
    question: str = Field(..., description="The user question")
    doc_ids: list[str] = Field(default_factory=list, description="Documents to include")
    messages: list[ChatMessage] = Field(default_factory=list, description="Recent chat history")


class SearchSource(BaseModel):
    doc_id: str = Field(..., description="Application-level document id")
    document_name: str = Field(..., description="Uploaded file name")
    title: str = Field(..., description="Matched section title")
    node_id: str = Field(..., description="PageIndex node id")
    locator: str = Field(..., description="Human readable page or line locator")
    page_range: str | None = Field(None, description="Page range for PDFs")
    line_number: int | None = Field(None, description="Line number for Markdown")


class SearchResponse(BaseModel):
    answer: str = Field(..., description="Final RAG answer")
    sources: list[SearchSource] = Field(default_factory=list)
    searched_documents: list[str] = Field(default_factory=list)


class DeleteDocumentResponse(BaseModel):
    deleted_id: str = Field(..., description="Deleted document id")
