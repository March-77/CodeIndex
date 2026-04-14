from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.routes.documents import router as documents_router
from backend.services.document_rag_service import document_rag_service


app = FastAPI(
    title="CodeIndex Document RAG",
    description="Upload a document, build a PageIndex tree, and search it with reasoning-based RAG.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(documents_router)


@app.get("/", summary="Service status")
def root() -> dict[str, str]:
    return {"message": "CodeIndex document RAG backend is running."}


@app.get("/health", summary="Health check")
def health() -> dict[str, int | str]:
    return {
        "status": "ok",
        "documents": len(document_rag_service.list_documents()),
    }
