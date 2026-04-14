from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, UploadFile

from backend.schemas.documents import (
    DeleteDocumentResponse,
    DocumentListResponse,
    DocumentSummary,
    SearchRequest,
    SearchResponse,
)
from backend.services.document_rag_service import document_rag_service


router = APIRouter(prefix="/api", tags=["documents"])


def as_http_error(exc: Exception) -> HTTPException:
    status_code = 400 if isinstance(exc, ValueError) else 500
    return HTTPException(status_code=status_code, detail=str(exc))


@router.get("/documents", response_model=DocumentListResponse, summary="List indexed documents")
def list_documents() -> DocumentListResponse:
    return DocumentListResponse(documents=document_rag_service.list_documents())


@router.post("/documents/upload", response_model=DocumentSummary, summary="Upload and index a document")
def upload_document(file: UploadFile = File(...)) -> DocumentSummary:
    try:
        summary = document_rag_service.upload_document(file)
    except Exception as exc:  # noqa: BLE001
        raise as_http_error(exc) from exc
    return DocumentSummary.model_validate(summary)


@router.delete(
    "/documents/{document_id}",
    response_model=DeleteDocumentResponse,
    summary="Delete a document and its PageIndex workspace",
)
def delete_document(document_id: str) -> DeleteDocumentResponse:
    try:
        payload = document_rag_service.delete_document(document_id)
    except Exception as exc:  # noqa: BLE001
        raise as_http_error(exc) from exc
    return DeleteDocumentResponse.model_validate(payload)


@router.post("/search", response_model=SearchResponse, summary="Run PageIndex RAG search")
def search_documents(request: SearchRequest) -> SearchResponse:
    try:
        result = document_rag_service.search(request)
    except Exception as exc:  # noqa: BLE001
        raise as_http_error(exc) from exc
    return SearchResponse.model_validate(result)
