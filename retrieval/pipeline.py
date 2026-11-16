import os
import json
from typing import List, Dict, Any, Optional
from core.llm_provider import llm_provider
from core.telemetry import log_debug_telemetry, ExecutionTimer
from retrieval.chroma_store import chroma_catalog_store
from retrieval.knowledge_graph import knowledge_graph
from retrieval.multimodal_store import multimodal_store

class AdvancedRAGPipeline:
    """
    Unified Industry-Grade Advanced RAG Pipeline coordinating:
    1. Pre-Retrieval Transformation (Query Rewriting & HyDE)
    2. Hybrid Sparse (BM25) + Dense (ChromaDB) Retrieval with RRF
    3. Second-Stage Cross-Encoder Reranking (50 down to 5)
    4. Dynamic GraphRAG Multihop Subgraph Expansion
    5. Multimodal Visual Document Retrieval (CLIP)
    """

    async def rewrite_query(self, query: str) -> str:
        """Lightweight LLM call to rewrite colloquial user queries into targeted search phrases."""
        prompt = [
            {"role": "system", "content": "You are a search query optimizer. Rewrite the user's e-commerce query to extract and emphasize the core product attributes, brand, and intent. Output ONLY the optimized query string."},
            {"role": "user", "content": query}
        ]
        res = await llm_provider.generate(messages=prompt, temperature=0.2, max_tokens=128)
        return res.content.strip()

    async def generate_hyde_document(self, query: str) -> str:
        """Generates a Theoretical Document (HyDE) to maximize semantic vector alignment."""
        prompt = [
            {"role": "system", "content": "You are a product catalog expert. Write a brief, factual description of a hypothetical product that perfectly matches the user's query. Output ONLY the description."},
            {"role": "user", "content": query}
        ]
        res = await llm_provider.generate(messages=prompt, temperature=0.3, max_tokens=256)
        return res.content.strip()

    async def execute_advanced_retrieval(
        self,
        original_query: str,
        top_k: int = 5,
        include_graph: bool = True,
        include_multimodal: bool = True
    ) -> Dict[str, Any]:
        """
        Executes end-to-end advanced hybrid retrieval with graph and multimodal augmentation.
        Returns top reranked product chunks, graph relations, and visual documents.
        """
        with ExecutionTimer(f"advanced_rag_pipeline_{original_query[:20]}"):
            # 1. Pre-retrieval Query Transformation (HyDE & Rewrite) & Entity Extraction
            from retrieval.chroma_store import extract_query_entities
            query_entities = extract_query_entities(original_query)
            optimized_query = await self.rewrite_query(original_query)
            hyde_doc = await self.generate_hyde_document(optimized_query)

            # 2. Hybrid Search & Second-Stage Cross-Encoder Reranking (50 -> top_k)
            # Pass HyDE for semantic dense vector matching, optimized query for BM25 lexical matching, and pre-filtered category
            products = chroma_catalog_store.query_inventory_advanced(
                dense_query=hyde_doc,
                sparse_query=optimized_query,
                top_k=top_k,
                category_filter=query_entities.get("category")
            )
            # Zero Noise-Match Gate: Any candidate with calibrated similarity < 35.0% is discarded as out-of-catalog noise
            products = [p for p in products if float(p.get("similarity_score", 0.0)) >= 0.35]
            refused_out_of_catalog = len(products) == 0

            # Query pgvector knowledge_embeddings directly for rich semantic grounded context
            from retrieval.vector_store import vector_store
            try:
                knowledge_chunks = vector_store.query_similar(query=hyde_doc, top_k=3)
            except Exception as vk_err:
                log_debug_telemetry("knowledge_chunk_retrieval_warning", {"error": str(vk_err)})
                knowledge_chunks = []

            # 3. Dynamic GraphRAG Subgraph Expansion
            graph_context = {}
            if include_graph and products:
                top_ids = [p["id"] for p in products[:3]]
                graph_context = knowledge_graph.query_subgraph(seed_ids=top_ids, max_hops=2, top_k=6)
                for p in products:
                    bundles = knowledge_graph.find_frequently_bought_together(p["id"], top_k=2)
                    if bundles:
                        p["graph_bundles"] = bundles

            # 4. Multimodal Visual Document Retrieval (CLIP)
            visual_documents = []
            if include_multimodal:
                visual_query = original_query
                # If query indicates invoices, warranty, or defect inspection, fetch relevant visual chunks
                visual_documents = multimodal_store.query_visual_documents(visual_query, top_k=2)

            log_debug_telemetry("advanced_rag_pipeline_executed", {
                "query": original_query[:60],
                "products_retrieved": len(products),
                "graph_edges_found": len(graph_context.get("edges", [])),
                "visual_docs_found": len(visual_documents)
            })

            return {
                "query": original_query,
                "optimized_query": optimized_query,
                "refused_out_of_catalog": refused_out_of_catalog,
                "products": products,
                "knowledge_chunks": knowledge_chunks,
                "graph_context": graph_context,
                "visual_documents": visual_documents,
                "citations": [
                    *[f"chunk_{p.get('id', idx)}" for idx, p in enumerate(products)],
                    *[f"kb_{k.get('id', idx)}" for idx, k in enumerate(knowledge_chunks)],
                    *[v.get("citations", [f"visual_{idx}"])[0] for idx, v in enumerate(visual_documents)]
                ]
            }

    async def ingest_unstructured_document(
        self,
        content: str,
        source_id: str,
        doc_type: str = "manual_or_review"
    ) -> Dict[str, Any]:
        """Ingests unstructured documents into Dynamic GraphRAG."""
        return await knowledge_graph.dynamic_extract_and_ingest(
            text=content,
            source_id=source_id,
            doc_type=doc_type
        )

    def ingest_visual_document(
        self,
        doc_id: str,
        image_path: str,
        doc_type: str,
        ocr_text: str,
        summary: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Ingests visual documents into Multimodal Document Store."""
        return multimodal_store.index_visual_document(
            doc_id=doc_id,
            image_path=image_path,
            doc_type=doc_type,
            ocr_text=ocr_text,
            summary=summary,
            metadata=metadata
        )


    async def retrieve_context(self, query: str, limit: int = 5) -> Dict[str, Any]:
        """API contract wrapper for backward compatibility with commerce and retrieval endpoints."""
        return await self.execute_advanced_retrieval(original_query=query, top_k=limit)


advanced_rag_pipeline = AdvancedRAGPipeline()
retrieval_pipeline = advanced_rag_pipeline
