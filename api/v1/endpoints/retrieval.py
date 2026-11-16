import asyncio
from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from core.security import validate_api_key
from retrieval.pipeline import retrieval_pipeline
from retrieval.vector_store import vector_store

router = APIRouter()


class DocumentIngestRequest(BaseModel):
    documents: List[str] = Field(..., min_length=1, description="List of raw text documents")
    metadatas: List[Dict[str, Any]] = Field(..., description="List of metadata dictionaries")
    ids: List[str] = Field(..., description="Unique document IDs")


class DocumentQueryRequest(BaseModel):
    query: str = Field(..., description="Search query string")
    top_k: int = Field(default=5, ge=1, le=50, description="Number of results to retrieve")


@router.post("/ingest", status_code=status.HTTP_201_CREATED, summary="Ingest Documents into Vector Store")
async def ingest_documents(
    request: DocumentIngestRequest,
    api_key: str = Depends(validate_api_key)
):
    success = await asyncio.to_thread(
        vector_store.upsert_documents,
        documents=request.documents,
        metadatas=request.metadatas,
        ids=request.ids
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Vector store document ingestion failed."
        )
    return {"status": "success", "ingested_count": len(request.ids)}


@router.post("/query", status_code=status.HTTP_200_OK, summary="Query Vector Database and Context Pipeline")
async def query_vector_store(
    request: DocumentQueryRequest,
    api_key: str = Depends(validate_api_key)
):
    result = await retrieval_pipeline.retrieve_context(query=request.query, limit=request.top_k)
    return result
