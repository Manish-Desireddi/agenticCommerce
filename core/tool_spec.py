"""
core/tool_spec.py

Typed tool specification that the LLM reasons over for dynamic tool selection.
Tools are described in a format the LLM can evaluate, rather than matched via keywords.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ToolSpec(BaseModel):
    """Declarative tool specification consumed by the IntentRouter for LLM-driven selection."""

    name: str = Field(description="Unique tool identifier used for dispatch")
    description: str = Field(description="Natural language description of what this tool does")
    parameters_schema: Dict[str, Any] = Field(
        default_factory=dict,
        description="JSON Schema describing the tool's input parameters",
    )
    required_context: List[str] = Field(
        default_factory=list,
        description="Data keys this tool needs from prior tool outputs (dependency chain)",
    )
    produces: List[str] = Field(
        default_factory=list,
        description="Data keys this tool outputs (downstream availability)",
    )
    category: str = Field(
        default="general",
        description="Functional category: retrieval | payment | audit | research",
    )


class ToolExecutionResult(BaseModel):
    """Standardized result envelope from any tool execution."""

    tool_name: str
    status: str = "completed"
    output: Dict[str, Any] = Field(default_factory=dict)
    summary: str = ""
    latency_ms: float = 0.0
    error: Optional[str] = None
