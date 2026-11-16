from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class AgentTask(BaseModel):
    task_id: str
    instruction: str
    context: Optional[Dict[str, Any]] = Field(default_factory=dict)
    parameters: Optional[Dict[str, Any]] = Field(default_factory=dict)


class AgentExecutionResult(BaseModel):
    task_id: str
    status: str
    output: Any
    latency_ms: float
    telemetry: Dict[str, Any] = Field(default_factory=dict)


class BaseAgent(ABC):
    def __init__(self, name: str, role: str) -> None:
        self.name = name
        self.role = role

    @abstractmethod
    async def execute(self, task: AgentTask) -> AgentExecutionResult:
        pass
