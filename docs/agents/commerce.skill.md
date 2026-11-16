# CommerceAgent Profile

## Agent Overview
- **Name:** CommerceAgent
- **Role:** Autonomous Multi-Agent ReAct Swarm & Pinecone Hybrid Retrieval
- **Engine:** Pinecone Serverless (`catalog` namespace) with BM25 Reciprocal Rank Fusion & Supabase pgvector Fallback

## Input Schemas
- **Query:** string
- **K-Value:** integer (Default: 12)
- **Retrieval Scope:** string ("narrow" for high precision, "broad" for semantic exploration)

## Tooling Boundaries
- Read-only semantic and lexical search across 10,032+ item catalog embeddings.
- Executes bounded multi-agent tool calls (`rag_search`, `crosssell_fetch`, `fraud_gating`).
- Cannot mutate products directly or execute unverified third-party vendor APIs.

## Deterministic Edge-Case Handling
- **Empty Index:** If vector retrieval returns empty results, gracefully returns an empty matches array and falls back to BM25 text ranker.
- **Low Confidence:** Matches with similarity scores below threshold are pruned from the RAG context to preserve orchestrator token windows.
- **Circuit Breaker:** If Pinecone Serverless latency exceeds bounds, automatically falls back to Supabase `knowledge_embeddings` table.
