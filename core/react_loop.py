"""UnifiedReActLoop: the single ReAct tool-calling loop (Phase 38 / EC5).

Replaces core/orchestrator.py (ReActExecutionEngine), agents/orchestrator.py (LangGraph master),
agents/react_orchestrator.py (re-export shim) and agents/dynamic_subagent_spawner.py.

Contract:
  * Tools run ONLY through core/mcp_server.py (JSON-RPC `tools/call`) with the verified caller context.
    Identity arguments a model supplies are stripped before dispatch; the server overwrites them anyway.
  * One LLM call per step, greedy, no model downgrade. No hidden passes: no verifier LLM, no convergence
    LLM, no memory-compressor LLM, no MCTS scoring.
  * Final answers are code-gated against tool evidence (amounts, stock claims, citations). After repeated
    rejection the result is typed `unverified` and the ungrounded figure is never returned.
  * Failures are typed (`error_code`), never prose dressed up as success. LLM unavailability raises
    `ReActUnavailableError` so callers can apply their own deterministic handling.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from typing import Any, Awaitable, Callable, Dict, List, Optional

from pydantic import BaseModel, Field, ValidationError, model_validator

from agents.base import AgentExecutionResult, AgentTask, BaseAgent
from core.telemetry import ExecutionTimer, log_debug_telemetry

MAX_STEPS = 6
LLM_TIMEOUT_S = 12.0
MAX_TOKENS = 900
MAX_VERIFICATION_REJECTIONS = 3
STAGNATION_REPEATS = 3
RAW_MEMORY_WINDOW = 6
OBSERVATION_CHARS = 1500
MAX_MALFORMED_IN_A_ROW = 2

_IDENTITY_KEYS = frozenset({
    "user_id", "customer_id", "sub", "email", "customer_email", "phone", "customer_phone",
    "claims", "authenticated_claims", "caller_context",
})
_CONTEXT_KEYS = ("action", "session_id", "product_id", "seen_product_ids", "customer_tier", "max_price_inr")
_AMOUNT_RE = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*([\d,]+(?:\.\d+)?)", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_STOCK_CLAIM_RE = re.compile(r"\b(?:in stock|out of stock|units? (?:left|available)|only \d+ left|sold out)\b", re.IGNORECASE)

_CORE_PROMPT = (
    "You are the shopping agent for an online store. Satisfy the shopper's request with a strict reason -> act -> observe loop. "
    "Call a tool only when you need data you do not have; stop and answer as soon as the request is satisfied. "
    "If a tool fails or returns nothing, try a different tool or say plainly that nothing was found. "
    "If the shopper asks for something the catalog does not carry, say so; do not invent products."
)

_SAFE_UNVERIFIED = (
    "I couldn't confirm the details of that answer against our catalog, so I'm not stating them. "
    "Here are the verified matches I found."
)
_SAFE_FAILED = "I wasn't able to complete that request. Please try rephrasing it or make it more specific."


class ReActUnavailableError(RuntimeError):
    """The model path is unavailable (killswitch, timeout, provider failure). Callers decide the fallback."""

    def __init__(self, error_code: str) -> None:
        super().__init__(error_code)
        self.error_code = error_code


class Citation(BaseModel):
    span: str = ""
    source_id: str


class ReActDecision(BaseModel):
    thought: str = ""
    action: str = ""
    action_input: Dict[str, Any] = Field(default_factory=dict)
    final_answer: str = ""
    clarification_needed: bool = False
    citations: List[Citation] = Field(default_factory=list)

    @model_validator(mode="after")
    def _exactly_one_of_action_or_answer(self) -> "ReActDecision":
        has_action = bool(self.action.strip())
        has_answer = bool(self.final_answer.strip())
        if has_action == has_answer:
            raise ValueError("decision must contain exactly one of action or final_answer")
        return self


class DbCheckpointStore:
    """Durable ReAct checkpoints (AgentCheckpointRecord)."""

    async def load(self, task_id: str) -> Optional[Dict[str, Any]]:
        from sqlalchemy import select
        from database.models import AgentCheckpointRecord, AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            res = await session.execute(
                select(AgentCheckpointRecord)
                .filter(AgentCheckpointRecord.task_id == str(task_id))
                .order_by(AgentCheckpointRecord.step.desc())
            )
            rec = res.scalars().first()
        if not rec:
            return None
        data = json.loads(rec.state_json) if isinstance(rec.state_json, str) else rec.state_json
        data = dict(data or {})
        data["step"] = rec.step
        data["user_id"] = rec.user_id
        return data

    async def save(self, task_id: str, user_id: str, step: int, state: Dict[str, Any]) -> None:
        from database.models import AgentCheckpointRecord, AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            session.add(AgentCheckpointRecord(
                checkpoint_id=f"ckpt_{task_id}_{step}_{uuid.uuid4().hex[:8]}",
                task_id=str(task_id),
                user_id=str(user_id),
                step=step,
                state_json=json.dumps(state, default=str),
            ))
            await session.commit()


async def _default_profile(user_id: str, query: str) -> str:
    from retrieval.three_tier_memory import three_tier_memory

    facts = await three_tier_memory.asearch_semantic_facts(user_id, query, top_k=2)
    return f"Verified shopper facts: {facts}"


def _collect_numbers(text: str) -> List[float]:
    out: List[float] = []
    for raw in _NUMBER_RE.findall(text or ""):
        try:
            out.append(float(raw.replace(",", "")))
        except ValueError:
            continue
    return out


def _collect_ids(node: Any, into: set) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("id", "product_id", "sku", "order_id") and isinstance(v, (str, int)):
                into.add(str(v))
            _collect_ids(v, into)
    elif isinstance(node, list):
        for v in node:
            _collect_ids(v, into)


def verify_answer(
    answer: str,
    citations: List[Citation],
    evidence_texts: List[str],
    evidence_ids: set,
    instruction: str,
    tool_calls: int,
) -> List[str]:
    """Deterministic evidence gate. Returns rejection codes (empty list = grounded)."""
    codes: List[str] = []
    amounts = []
    for raw in _AMOUNT_RE.findall(answer or ""):
        try:
            amounts.append(float(raw.replace(",", "")))
        except ValueError:
            continue
    if amounts:
        if tool_calls == 0:
            codes.append("NO_TOOL_EVIDENCE")
        else:
            known = _collect_numbers(" ".join(evidence_texts))[:400] + _collect_numbers(instruction)
            allowed = set(round(n, 2) for n in known)
            pairs = set()
            small = known[:60]
            for i, a in enumerate(small):
                for b in small[i + 1:]:
                    pairs.add(round(a + b, 2))
            if any(round(a, 2) not in allowed and round(a, 2) not in pairs for a in amounts):
                codes.append("UNGROUNDED_AMOUNT")
    if _STOCK_CLAIM_RE.search(answer or "") and "stock" not in " ".join(evidence_texts).lower():
        codes.append("UNGROUNDED_STOCK_CLAIM")
    if any(c.source_id not in evidence_ids for c in citations):
        codes.append("UNGROUNDED_CITATION")
    return codes


class UnifiedReActLoop(BaseAgent):
    def __init__(
        self,
        llm: Any = None,
        mcp: Any = None,
        checkpoints: Any = None,
        killswitch: Any = None,
        profile_provider: Optional[Callable[[str, str], Awaitable[str]]] = None,
        max_steps: int = MAX_STEPS,
        llm_timeout_s: float = LLM_TIMEOUT_S,
    ) -> None:
        super().__init__(name="unified-react-loop", role="Single MCP-backed ReAct tool-calling loop")
        self._llm = llm
        self._mcp = mcp
        self._checkpoints = checkpoints
        self._killswitch = killswitch
        self._profile_provider = profile_provider
        self.max_steps = max_steps
        self.llm_timeout_s = llm_timeout_s

    # ── lazily bound collaborators ─────────────────────────────────────────
    def _provider(self) -> Any:
        if self._llm is None:
            from core.llm_provider import llm_provider
            self._llm = llm_provider
        return self._llm

    def _server(self) -> Any:
        if self._mcp is None:
            from core.mcp_server import mcp_server
            self._mcp = mcp_server
        return self._mcp

    def _store(self) -> Any:
        if self._checkpoints is None:
            self._checkpoints = DbCheckpointStore()
        return self._checkpoints

    def _switch(self) -> Any:
        if self._killswitch is None:
            from core.cost_killswitch import cost_killswitch
            self._killswitch = cost_killswitch
        return self._killswitch

    # ── telemetry (never blocks the loop) ──────────────────────────────────
    async def _publish(self, user_id: str, payload: Dict[str, Any]) -> None:
        try:
            from core.redis_bus import redis_bus
            await redis_bus.publish(f"a2a:telemetry:{user_id}", payload)
        except Exception as exc:
            log_debug_telemetry("react_telemetry_publish_skipped", {"error": type(exc).__name__})

    # ── MCP dispatch ───────────────────────────────────────────────────────
    async def _call_tool(self, name: str, args: Dict[str, Any], claims: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Returns {"ok": bool, "data": Any, "error": {"error_code","message"}|None}."""
        resp = await self._server().handle_request(
            {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "tools/call", "params": {"name": name, "arguments": args}},
            caller_context=claims,
        )
        if "error" in resp:
            return {"ok": False, "data": None, "error": {"error_code": "MCP_PROTOCOL_ERROR", "message": "The tool service rejected the request."}}
        result = resp.get("result") or {}
        text = ((result.get("content") or [{}])[0]).get("text", "")
        try:
            body = json.loads(text) if text else None
        except json.JSONDecodeError:
            body = {"text": text[:500]}
        if result.get("isError"):
            err = body if isinstance(body, dict) else {}
            return {"ok": False, "data": None, "error": {"error_code": err.get("error_code", "TOOL_EXECUTION_ERROR"), "message": err.get("message", "Tool execution failed.")}}
        if isinstance(body, dict) and isinstance(body.get("error_state"), dict) and body["error_state"].get("has_error"):
            es = body["error_state"]
            return {"ok": False, "data": None, "error": {"error_code": es.get("code") or "TOOL_EXECUTION_FAILURE", "message": str(es.get("message") or "Tool reported an error.")[:300]}}
        data = body.get("data") if isinstance(body, dict) and "data" in body and "error_state" in body else body
        return {"ok": True, "data": data, "error": None}

    @staticmethod
    def _extract_evidence(data: Any, recs: List[Dict[str, Any]], seen: set) -> Dict[str, Any]:
        found: Dict[str, Any] = {"checkout": None, "gating": None}

        def add(item: Any) -> None:
            if isinstance(item, dict) and item.get("id") is not None and str(item["id"]) not in seen and (item.get("title") or item.get("price_inr") is not None):
                seen.add(str(item["id"]))
                recs.append(item)

        payloads = [data] if isinstance(data, dict) else []
        if isinstance(data, list):
            for it in data:
                add(it)
        for p in payloads:
            for key in ("items", "products", "bundles"):
                if isinstance(p.get(key), list):
                    for it in p[key]:
                        add(it)
            if isinstance(p.get("product"), dict):
                add(p["product"])
            if isinstance(p.get("order"), dict):
                found["checkout"] = p["order"]
            if "gate_decision" in p:
                found["gating"] = p["gate_decision"]
        return found

    # ── main loop ──────────────────────────────────────────────────────────
    async def execute(self, task: AgentTask) -> AgentExecutionResult:
        with ExecutionTimer(f"react_loop_{task.task_id}"):
            return await self._execute(task)

    async def _execute(self, task: AgentTask) -> AgentExecutionResult:
        from core.cost_killswitch import DegradationTier
        from core.llm_provider import DecodingProfile
        from core.sanitization_proxy import InterAgentSanitizationProxy

        start = time.perf_counter()
        params = task.parameters or {}
        claims: Optional[Dict[str, Any]] = params.get("claims") if isinstance(params.get("claims"), dict) else None
        user_id = str((claims or {}).get("user_id") or (claims or {}).get("sub") or params.get("user_id") or "anonymous")

        if self._switch().get_active_tier(user_id) != DegradationTier.TIER_0_NORMAL:
            raise ReActUnavailableError("COST_KILLSWITCH_ACTIVE")

        instruction = InterAgentSanitizationProxy().sanitize(task.instruction, sender="client", recipient="react_loop").sanitized_content
        tools = self._server().executable_tool_schemas()
        tools_by_name = {t["name"]: t for t in tools}

        provider = self._profile_provider or _default_profile
        try:
            profile_context = await provider(user_id, instruction)
        except Exception as exc:
            log_debug_telemetry("react_profile_context_skipped", {"error": type(exc).__name__})
            profile_context = ""

        # Memory is restored only from the server-side checkpoint store, never from caller-supplied parameters
        # (those would be replayed to the model as trusted assistant turns).
        memory: List[Dict[str, Any]] = []
        resumed_state: Optional[Dict[str, Any]] = None
        react_trace: List[Dict[str, Any]] = []
        resumed = 0
        try:
            ckpt = await self._store().load(task.task_id)
            # A checkpoint holds the owner's tool results (orders, addresses), so it resumes only for that owner.
            if ckpt and str(ckpt.get("user_id") or "") != user_id:
                log_debug_telemetry("react_checkpoint_owner_mismatch", {"task_id": task.task_id})
                ckpt = None
            if ckpt:
                resumed = int(ckpt.get("step") or 0)
                resumed_state = ckpt
                if isinstance(ckpt.get("memory"), list):
                    memory = ckpt["memory"]
                if isinstance(ckpt.get("react_trace"), list):
                    react_trace = ckpt["react_trace"]
        except Exception as exc:
            log_debug_telemetry("react_checkpoint_resume_skipped", {"error": type(exc).__name__})

        system_prompt = (
            _CORE_PROMPT
            + "\n\n"
            + (profile_context or "")
            + "\n\nAvailable MCP tools (call only these, with arguments matching inputSchema):\n"
            + json.dumps([{"name": t["name"], "description": t["description"], "inputSchema": t["inputSchema"]} for t in tools], ensure_ascii=False)
            + "\n\nRules: respond with JSON {thought, action, action_input, final_answer, clarification_needed, citations[{span, source_id}]}. "
            "Provide EITHER an action OR a final_answer, never both. Never put user ids, emails or phone numbers in action_input; "
            "identity is bound by the platform. Quote only prices, stock and ids that tools returned. "
            "Cite source ids for every product or order you mention."
        )
        public_context = {k: params[k] for k in _CONTEXT_KEYS if k in params and params[k] is not None}
        user_prompt = f"User Query: {instruction}\nTask Context: {json.dumps(public_context, default=str)}"

        recs: List[Dict[str, Any]] = []
        seen_ids: set = set()
        evidence_texts: List[str] = []
        evidence_ids: set = set()
        tool_nodes: List[str] = []
        checkout_data: Optional[Dict[str, Any]] = None
        gating_status: Optional[str] = None
        action_counts: Dict[str, int] = {}
        tool_calls = 0
        llm_calls = 0
        rejections = 0
        malformed_in_a_row = 0
        iteration = resumed
        model_profile = ""
        status = "failed"
        error_code: Optional[str] = None
        explanation = ""
        citations_out: List[str] = []
        clarification = False

        if resumed_state:
            # Rebuild the evidence the answer gate checks against; otherwise a resumed run would reject
            # every grounded answer (NO_TOOL_EVIDENCE) and burn its rejection budget.
            evidence_texts = [str(t) for t in (resumed_state.get("evidence_texts") or [])]
            evidence_ids = set(str(i) for i in (resumed_state.get("evidence_ids") or []))
            tool_calls = int(resumed_state.get("tool_calls") or 0)
            recs = [r for r in (resumed_state.get("recs") or []) if isinstance(r, dict)]
            seen_ids = {str(r.get("id")) for r in recs}
            checkout_data = resumed_state.get("checkout") or None
            gating_status = resumed_state.get("gating_status") or None
            tool_nodes = [str(n) for n in (resumed_state.get("tool_nodes") or [])]

        steps_this_run = 0
        while True:
            if steps_this_run >= self.max_steps:
                react_trace.append({"step": iteration + 1, "action": "CONVERGENCE_FAILED", "status": "failed", "error_code": "MAX_REACT_STEPS_EXCEEDED"})
                error_code = "MAX_REACT_STEPS_EXCEEDED"
                explanation = _SAFE_FAILED
                break
            steps_this_run += 1
            iteration += 1

            messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
            for m in memory[-RAW_MEMORY_WINDOW:]:
                messages.append({"role": "assistant", "content": str(m.get("agent_action_str", ""))})
                messages.append({"role": "user", "content": f"Tool Response: {str(m.get('observation', ''))[:OBSERVATION_CHARS]}"})

            try:
                resp = await asyncio.wait_for(
                    self._provider().generate(
                        messages=messages,
                        response_format={"type": "json_object"},
                        temperature=0.0,
                        max_tokens=MAX_TOKENS,
                        allow_degrade=False,
                        min_tier="standard",
                        decoding_profile=DecodingProfile.GREEDY_DETERMINISTIC,
                        custom_api_key=params.get("openrouter_api_key"),
                    ),
                    timeout=self.llm_timeout_s,
                )
            except (asyncio.TimeoutError, TimeoutError):
                raise ReActUnavailableError("LLM_TIMEOUT")
            except Exception as exc:
                log_debug_telemetry("react_llm_error", {"error": type(exc).__name__})
                raise ReActUnavailableError("LLM_ERROR")
            llm_calls += 1
            model_profile = getattr(resp, "model_profile", "") or model_profile
            raw = getattr(resp, "content", "") or ""

            try:
                decision = ReActDecision.model_validate(json.loads(raw))
                malformed_in_a_row = 0
            except (json.JSONDecodeError, ValidationError, TypeError):
                malformed_in_a_row += 1
                react_trace.append({"step": iteration, "action": "MALFORMED_OUTPUT", "status": "failed", "error_code": "MALFORMED_MODEL_OUTPUT"})
                if malformed_in_a_row >= MAX_MALFORMED_IN_A_ROW:
                    error_code = "MALFORMED_MODEL_OUTPUT"
                    explanation = _SAFE_FAILED
                    break
                memory.append({"agent_action_str": raw[:500], "observation": "Error: output did not match the required JSON schema (exactly one of action or final_answer). Correct it."})
                continue

            # ── final answer ────────────────────────────────────────────
            if decision.final_answer.strip():
                codes = verify_answer(decision.final_answer, decision.citations, evidence_texts, evidence_ids, instruction, tool_calls)
                if not codes and decision.clarification_needed:
                    clarification = True
                    explanation = decision.final_answer.strip()
                    status = "success"
                    react_trace.append({"step": iteration, "thought": decision.thought, "action": "HALT_FOR_INPUT", "status": "completed"})
                    break
                if codes:
                    rejections += 1
                    note = f"Self-check rejected your final answer ({', '.join(codes)}). Use only figures, stock and ids returned by tools, then answer again."
                    react_trace.append({"step": iteration, "thought": decision.thought, "action": "VERIFICATION_REJECTED", "observation_summary": note[:200], "status": "failed", "error_code": ",".join(codes)})
                    memory.append({"agent_action_str": raw[:500], "observation": note})
                    if rejections >= MAX_VERIFICATION_REJECTIONS:
                        status = "unverified"
                        error_code = "ANSWER_NOT_VERIFIED"
                        explanation = _SAFE_UNVERIFIED
                        break
                    continue
                react_trace.append({"step": iteration, "thought": decision.thought, "action": "HALT", "status": "completed"})
                explanation = decision.final_answer.strip()
                citations_out = [c.source_id for c in decision.citations]
                status = "success"
                break

            # ── tool call ───────────────────────────────────────────────
            tool_name = decision.action.strip()
            if tool_name not in tools_by_name:
                react_trace.append({"step": iteration, "thought": decision.thought, "action": tool_name, "status": "failed", "error_code": "UNKNOWN_TOOL"})
                memory.append({"agent_action_str": raw[:500], "observation": json.dumps({"error_code": "UNKNOWN_TOOL", "message": f"Tool '{tool_name[:40]}' is not available. Use one of: {sorted(tools_by_name)}"})})
                continue

            args = {k: v for k, v in decision.action_input.items() if k not in _IDENTITY_KEYS}
            required = list((tools_by_name[tool_name].get("inputSchema") or {}).get("required") or [])
            missing = [r for r in required if r not in args]
            if missing:
                react_trace.append({"step": iteration, "thought": decision.thought, "action": tool_name, "status": "failed", "error_code": "INVALID_TOOL_ARGUMENTS"})
                memory.append({"agent_action_str": raw[:500], "observation": json.dumps({"error_code": "INVALID_TOOL_ARGUMENTS", "message": f"Missing required arguments: {missing}"})})
                continue

            fingerprint = f"{tool_name}:{json.dumps(args, sort_keys=True, default=str)}"
            action_counts[fingerprint] = action_counts.get(fingerprint, 0) + 1
            if action_counts[fingerprint] >= STAGNATION_REPEATS:
                react_trace.append({"step": iteration, "thought": decision.thought, "action": "CONVERGENCE_FAILED", "status": "failed", "error_code": "ACTION_STAGNATION_DETECTED"})
                error_code = "ACTION_STAGNATION_DETECTED"
                explanation = _SAFE_FAILED
                break

            t0 = time.perf_counter()
            await self._publish(user_id, {"event": "tool_execution_start", "task_id": task.task_id, "tool": tool_name, "iteration": iteration})
            outcome = await self._call_tool(tool_name, args, claims)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            tool_calls += 1
            tool_nodes.append(tool_name)

            if outcome["ok"]:
                data = outcome["data"]
                evidence_texts.append(json.dumps(data, default=str)[:20000])
                _collect_ids(data, evidence_ids)
                found = self._extract_evidence(data, recs, seen_ids)
                checkout_data = found["checkout"] or checkout_data
                gating_status = found["gating"] or gating_status
                obs_text = json.dumps(data, default=str)[:OBSERVATION_CHARS]
                trace_status, trace_code = "completed", None
            else:
                obs_text = json.dumps(outcome["error"])
                trace_status, trace_code = "failed", outcome["error"]["error_code"]

            entry = {"step": iteration, "thought": decision.thought, "action": tool_name, "observation_summary": obs_text[:200], "status": trace_status, "latency_ms": latency_ms}
            if trace_code:
                entry["error_code"] = trace_code
            react_trace.append(entry)
            memory.append({"agent_action_str": raw[:500], "observation": obs_text})
            try:
                await self._store().save(task.task_id, user_id, iteration, {
                    "step": iteration, "memory": memory, "react_trace": react_trace, "status": "in_progress",
                    "evidence_texts": evidence_texts, "evidence_ids": sorted(evidence_ids), "tool_calls": tool_calls,
                    "recs": recs, "checkout": checkout_data, "gating_status": gating_status, "tool_nodes": tool_nodes,
                })
            except Exception as exc:
                log_debug_telemetry("react_checkpoint_persist_skipped", {"error": type(exc).__name__})
            await self._publish(user_id, {"event": "tool_execution_end", "task_id": task.task_id, "tool": tool_name, "status": trace_status, "latency_ms": latency_ms})

        latency_total = round((time.perf_counter() - start) * 1000.0, 2)
        if status == "unverified" or status == "failed":
            if not explanation or explanation in (_SAFE_FAILED, _SAFE_UNVERIFIED):
                if recs:
                    prices = [float(r.get("price_inr") or 0.0) for r in recs if r.get("price_inr")]
                    p_min = min(prices) if prices else 0.0
                    p_max = max(prices) if prices else 0.0
                    if p_min > 0 and p_max > 0 and p_min != p_max:
                        explanation = f"Found {len(recs)} matching products priced between ₹{p_min:,.2f} and ₹{p_max:,.2f}."
                    elif p_min > 0:
                        explanation = f"Found {len(recs)} matching products starting at ₹{p_min:,.2f}."
                    else:
                        explanation = f"Found {len(recs)} matching products from our verified catalog."
                elif checkout_data:
                    title = checkout_data.get("product_title") or "item"
                    amt = checkout_data.get("total_amount_inr") or checkout_data.get("amount_inr")
                    if amt:
                        explanation = f"Prepared order checkout for {title} (₹{float(amt):,.2f})."
                    else:
                        explanation = f"Prepared order checkout for {title}."
                elif not explanation:
                    explanation = _SAFE_FAILED

        nodes = [{"id": "intent_root", "label": "User Intent", "nodeType": "agent"}]
        for i, name in enumerate(tool_nodes):
            nodes.append({"id": f"tool_{i}_{name}", "label": name, "nodeType": "tool"})
        nodes.append({"id": "synthesis", "label": "Answer", "nodeType": "agent"})
        edges = [{"id": f"e{i}", "source": nodes[i]["id"], "target": nodes[i + 1]["id"], "label": "next"} for i in range(len(nodes) - 1)]

        output = {
            "status": status,
            "error_code": error_code,
            "query": task.instruction,
            "routing_strategy": "Unified MCP ReAct Loop",
            "react_trace": react_trace,
            "recommendations": recs[:6],
            "agent_explanation": explanation,
            "checkout": checkout_data,
            "gating_status": gating_status,
            "citations": citations_out,
            "requires_clarification": clarification,
            "model_profile": model_profile,
            "memory": memory,
            "subagents_spawned": [],
            "execution_graph": {"nodes": nodes, "edges": edges},
        }
        output["agent_result"] = {
            "action": "react_execution",
            "parameters": {k: output[k] for k in ("recommendations", "agent_explanation", "checkout", "citations")},
            "success": status == "success",
            "error": error_code,
            "metadata": {"checkout_res": checkout_data, "latency_ms": latency_total},
        }
        await self._publish(user_id, {"event": "graph.topology", "task_id": task.task_id, "nodes": nodes, "edges": edges})
        log_debug_telemetry("react_loop_executed", {"status": status, "error_code": error_code, "tool_calls": tool_calls, "llm_calls": llm_calls, "latency_ms": latency_total})
        return AgentExecutionResult(
            task_id=task.task_id,
            status=status,
            output=output,
            latency_ms=latency_total,
            telemetry={"iterations": len(react_trace), "llm_calls": llm_calls, "tool_calls": tool_calls},
        )


react_loop = UnifiedReActLoop()
