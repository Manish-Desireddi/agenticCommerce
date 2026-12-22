"""One shopper's agent state and orders must never reach another shopper."""
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from agents.base import AgentTask
from core.cost_killswitch import DegradationTier
from core.react_loop import UnifiedReActLoop
from core.security import create_access_token
from main import app


class _Reply:
    model_profile = "scripted"

    def __init__(self, body):
        self.content = json.dumps(body)


class _LLM:
    def __init__(self):
        self.prompts = []

    async def generate(self, messages, **kwargs):
        self.prompts.append(json.dumps(messages))
        return _Reply({"final_answer": "Nothing to report."})


class _Normal:
    def get_active_tier(self, user_id=None):
        return DegradationTier.TIER_0_NORMAL


class _AliceCheckpoint:
    async def load(self, task_id):
        return {"step": 1, "user_id": "alice", "tool_calls": 1, "checkout": {"order_id": "ord_alice"},
                "memory": [{"agent_action_str": "{}", "observation": "ord_alice"}]}

    async def save(self, *args):
        return None


async def _no_profile(user_id, query):
    return ""


@pytest.mark.parametrize("caller,resumes", [("alice", True), ("bob", False)])
async def test_checkpoint_resumes_only_for_its_owner(caller, resumes):
    llm = _LLM()
    loop = UnifiedReActLoop(llm=llm, checkpoints=_AliceCheckpoint(), killswitch=_Normal(), profile_provider=_no_profile)
    res = await loop.execute(AgentTask(task_id="shared", instruction="my last order", parameters={"claims": {"user_id": caller}}))
    assert ("ord_alice" in llm.prompts[0]) is resumes
    assert bool(res.output["checkout"]) is resumes


async def test_order_tool_shows_an_order_only_to_its_owner():
    from agents.tools import check_return_tool, my_orders_tool
    from database.models import OrderRecord, SessionLocal
    owner, oid = f"usr_owner_{uuid.uuid4().hex[:8]}", f"ord_iso_{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(OrderRecord(order_id=oid, user_id=owner, product_id="prod_wea_10016", amount_inr=1299.0, status="PAID",
                           delivery_status="PROCESSING"))
        db.commit()
    try:
        mine = await my_orders_tool(order_id=oid.upper(), caller_context={"user_id": owner})
        assert [o["order_id"] for o in mine["orders"]] == [oid] and mine["orders"][0]["amount_inr"] == 1299.0
        stranger = {"user_id": "usr_stranger"}
        assert (await my_orders_tool(order_id=oid, caller_context=stranger))["orders"] == []
        with pytest.raises(ValueError):
            await check_return_tool(order_id=oid, problem="broken", caller_context=stranger)
        with pytest.raises(PermissionError):
            await my_orders_tool(order_id=oid)
    finally:
        with SessionLocal() as db:
            db.query(OrderRecord).filter(OrderRecord.order_id == oid).delete()
            db.commit()


def test_agent_activity_is_private_to_the_caller():
    client = TestClient(app)
    assert client.get("/api/v1/architecture/message-bus").status_code == 401
    token = create_access_token({"sub": f"usr_{uuid.uuid4().hex[:8]}", "role": "shopper", "tier": "standard"})
    res = client.get("/api/v1/architecture/message-bus", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200 and res.json() == []
