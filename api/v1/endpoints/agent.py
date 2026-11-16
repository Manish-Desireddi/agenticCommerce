import uuid
import logging
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from core.react_loop import react_loop, ReActUnavailableError
from fastapi import HTTPException
from agents.base import AgentTask
from core.security import get_verified_caller, AuthenticatedIdentity

logger = logging.getLogger(__name__)

router = APIRouter()

class WorkflowRunRequest(BaseModel):
    workflow_name: str = Field(default="default_orchestration", description="Target workflow identifier")
    instruction: str = Field(..., description="Task prompt or instruction for the agent")
    context: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Contextual payload")
    parameters: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Execution parameters")

class WorkflowRunResponse(BaseModel):
    workflow_id: str
    workflow_name: str
    status: str
    result: Any
    latency_ms: float
    telemetry: Dict[str, Any]

@router.post("/run", response_model=WorkflowRunResponse, status_code=status.HTTP_200_OK, summary="Trigger Agentic Workflow")
async def trigger_workflow(
    request: WorkflowRunRequest,
    current_user: AuthenticatedIdentity = Depends(get_verified_caller)
):
    params = dict(request.parameters or {})
    # Cryptographically bind customer identity claims to execution parameters
    params.setdefault("email", current_user.email)
    params.setdefault("phone", current_user.phone)
    params.setdefault("customer_tier", current_user.tier)
    params.setdefault("customer_id", current_user.sub)
    params["claims"] = current_user.to_context()

    task = AgentTask(
        task_id=str(uuid.uuid4()),
        instruction=request.instruction,
        context=request.context,
        parameters=params
    )
    try:
        res = await react_loop.execute(task)
    except ReActUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The agent is temporarily unavailable. Please try again shortly.",
            headers={"X-Error-Code": exc.error_code},
        )
    
    return WorkflowRunResponse(
        workflow_id=res.task_id,
        workflow_name=request.workflow_name,
        status=res.status,
        result=res.output,
        latency_ms=res.latency_ms,
        telemetry=res.telemetry
    )
