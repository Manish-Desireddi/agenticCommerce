# Contributing to Agentic Commerce Engine

Thank you for your interest in contributing to Agentic Commerce Engine. This document outlines development guidelines, code quality expectations, and the pull request workflow.

---

## 1. Development Principles

- **Production Grade Realism**: Zero placeholders, mocks, or synthetic fallbacks in production paths. All endpoints, tools, and background tasks must execute authentic business logic.
- **Fail-Closed Distributed Reliability**: If a distributed infrastructure service (PostgreSQL, Redis, vector storage) is unreachable, the system must fail-closed with appropriate HTTP 503 / 502 status codes.
- **Strict Cryptographic Boundaries**: Never trust client-supplied user identifiers in request bodies. Identity must derive strictly from verified Bearer JWT tokens.
- **Single-Polarity Dark Design System**: The storefront and agent consoles adhere strictly to the Solid Blue Edition dark tokens (`#0A0A0A` base, `#141414` surface, `#1E1E1E` interactive, `#27272A` border, `#0052FF` accent, `#FAFAFA` text). Light utility classes (`bg-white`, `bg-slate-50`) are prohibited.

---

## 2. Local Setup

### Backend (Python 3.11+)

1. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   ```
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Copy environment configuration:
   ```bash
   cp .env.example .env
   ```
4. Start development server:
   ```bash
   uvicorn main:app --reload --port 8000
   ```

### Frontend (Next.js 15+ / React 19)

1. Navigate to frontend directory and install dependencies:
   ```bash
   cd frontend
   npm install
   ```
2. Copy environment configuration:
   ```bash
   cp .env.example .env.local
   ```
3. Run the development server:
   ```bash
   npm run dev
   ```

---

## 3. Testing Standards

Every contribution must pass the test suite before submitting a pull request:

- **Backend Pytest**:
  ```bash
  pytest tests/
  ```
- **Frontend Production Build**:
  ```bash
  npm --prefix frontend run build
  ```
- **Playwright E2E Verification**:
  ```bash
  npx playwright test tests/e2e_storefront.spec.ts
  ```

---

## 4. Branching & Commit Conventions

- Use feature branches branched from `main`: `git checkout -b feature/your-feature-name`.
- Write concise, conventional commit messages: `feat:`, `fix:`, `refactor:`, `perf:`, `test:`.
- Ensure all tests pass and linters succeed before opening a pull request.
