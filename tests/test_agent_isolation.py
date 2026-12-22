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


def _headers(sub):
    return {"Authorization": f"Bearer {create_access_token({'sub': sub, 'role': 'shopper', 'tier': 'standard'})}"}


def test_order_tracking_works_for_the_owner_and_hides_the_order_from_others():
    from database.models import OrderRecord, SessionLocal
    owner, oid = f"usr_owner_{uuid.uuid4().hex[:8]}", f"ord_iso_{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(OrderRecord(order_id=oid, user_id=owner, product_id="prod_wea_10016", amount_inr=1299.0, status="PAID",
                           delivery_status="PROCESSING"))
        db.commit()
    try:
        client = TestClient(app)
        mine = client.post("/api/v1/commerce/chat", json={"query": f"track {oid}"}, headers=_headers(owner))
        assert mine.status_code == 200, mine.text
        assert mine.json()["output"]["order_telemetry"]["amount_inr"] == 1299.0
        other = client.post("/api/v1/commerce/chat", json={"query": f"track {oid}"}, headers=_headers("usr_stranger"))
        assert other.status_code == 200
        assert other.json()["output"]["order_telemetry"] is None and "1,299" not in other.text
    finally:
        with SessionLocal() as db:
            db.query(OrderRecord).filter(OrderRecord.order_id == oid).delete()
            db.commit()
