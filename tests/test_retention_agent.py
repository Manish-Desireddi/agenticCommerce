from unittest.mock import patch, AsyncMock
from dataclasses import dataclass
import os
import sys

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import asyncio
from services.retention_service import retention_service
from retrieval.policy_store import policy_vector_store
import pytest
from agents.base import AgentTask


def test_policy_vector_store_indexing():
    """Verify that merchant policies are indexed and searchable via FAISS."""
    print("Testing Policy Vector Store Indexing...")
    policies = policy_vector_store.get_all_policies()
    assert len(policies) >= 7, f"Expected at least 7 indexed merchant policy rules, got {len(policies)}."

    # Test query for water spillage
    matches = policy_vector_store.search_policies("customer dropped laptop in water and spilled coffee", top_k=2)
    assert len(matches) > 0, "No policy matches found for liquid damage query."
    assert any("Exclusion" in m["category"] or "Liquid" in m["title"] for m in matches), "Exclusion policy not matched."
    print("[OK] Policy Vector Store Indexing Passed.")


@patch("core.llm_provider.llm_provider.generate", new_callable=AsyncMock)
def test_evaluate_claim_approved_warranty(mock_generate):
    @dataclass
    class FakeLLMResponse:
        content: str
        model_profile: str = "mocked-llm"
    
    def _side_effect(*args, **kwargs):
        sys_msg = kwargs.get('messages', [{}, {}])[0].get('content', '')
        usr_msg = kwargs.get('messages', [{}, {}])[1].get('content', '')
        
        if 'Classify this' in usr_msg:
            return FakeLLMResponse(content='{"primary_intent": "evaluate", "confidence": 0.99, "extracted_entities": {}}')
        elif 'Resolution Judge Agent' in sys_msg:
            return FakeLLMResponse(content='{"reasoning": "Perfect", "policy_adherence": 5, "context_relevance": 5, "groundedness": 5}')
        
        return FakeLLMResponse(content='{"decision": "APPROVED", "rejection_reason": "", "depreciation_amount": 0.0, "restocking_fee": 0.0, "refund_amount": 32999.0, "store_credit_amount": 0.0, "reasoning_summary": "mocked approve"}')
    mock_generate.side_effect = _side_effect

    from database.models import SessionLocal, OrderRecord
    with SessionLocal() as db:
        ord_rec = db.query(OrderRecord).filter(OrderRecord.order_id == "order_test_1001").first()
        if not ord_rec:
            ord_rec = OrderRecord(
                order_id="order_test_1001",
                user_id="default_user",
                product_id="prod_00001",
                amount_inr=32999.0,
                status="delivered",
                delivery_status="DELIVERED",
                razorpay_payment_id="pay_captured_order_1001"
            )
            db.add(ord_rec)
        else:
            ord_rec.razorpay_payment_id = "pay_captured_order_1001"
            ord_rec.delivery_status = "DELIVERED"
            ord_rec.status = "delivered"
        db.commit()

    """Test claim within warranty window is approved with grounded citation."""
    print("Testing Claim Evaluation (Approved Warranty)...")
    eval_res = retention_service.evaluate_claim(
        order_id="order_test_1001",
        product_id="prod_00001",
        claim_reason="Cooling fan bearing is vibrating loudly and causing overheating",
        days_since_delivery=5,
        condition_opened=True
    )
    print("LLM RAW OUTPUT WAS:", eval_res); assert eval_res["decision"] in ["APPROVED", "CONDITIONAL_OFFER"], f"Unexpected decision: {eval_res['decision']}"
    assert eval_res["resolutions"]["refund"]["eligible"] is True
    assert eval_res["resolutions"]["store_credit"]["eligible"] is True
    
    assert eval_res["matched_policy"]["confidence_score"] > 0.20
    print("[OK] Approved Warranty Evaluation Passed.")


@patch("core.llm_provider.llm_provider.generate", new_callable=AsyncMock)
def test_evaluate_claim_rejected_water_damage(mock_generate):
    @dataclass
    class FakeLLMResponse:
        content: str
        model_profile: str = "mocked-llm"
    mock_generate.return_value = FakeLLMResponse(content='{"decision": "REJECTED", "rejection_reason": "Liquid exclusion policy matched", "depreciation_amount": 0.0, "restocking_fee": 0.0, "refund_amount": 0.0, "store_credit_amount": 0.0, "reasoning_summary": "mocked reject liquid"}')

    """Test liquid spillage exclusion is strictly rejected."""
    print("Testing Claim Evaluation (Rejected Water Damage)...")
    eval_res = retention_service.evaluate_claim(
        order_id="order_test_1002",
        product_id="prod_00001",
        claim_reason="Spilled a glass of water on the motherboard and unit died",
        days_since_delivery=4,
        condition_opened=True
    )
    assert eval_res["decision"] == "REJECTED", f"Expected REJECTED decision, got {eval_res['decision']}"
    assert "liquid" in eval_res["rejection_reason"].lower() or "exclusion" in eval_res["rejection_reason"].lower()
    assert eval_res["resolutions"]["refund"]["eligible"] is False
    print("[OK] Rejected Water Damage Evaluation Passed.")


@patch("services.retention_service.payment_provider.create_payment_link")
@patch("services.retention_service.payment_provider.issue_refund")
@patch("services.retention_service.inventory_lock_manager.release_lock")
def test_execute_resolution_actions(mock_release_lock, mock_issue_refund, mock_create_link):
    mock_issue_refund.return_value = {'id': 'mock_pay_123'}
    mock_create_link.return_value = {
        'id': 'plink_test_123',
        'short_url': 'https://rzp.io/i/plink_test_123',
        'status': 'created'
    }
    """Test executing Refund, Upsell Exchange Link, and Store Credit Voucher."""
    print("Testing Bounded Resolution Actions...")
    # Seed order with captured Razorpay payment ID to exercise live gateway refund path
    from database.models import SessionLocal, OrderRecord, AuditRecord
    with SessionLocal() as db:
        test_ids = ["order_test_2001", "order_test_2002", "order_test_2003"]
        db.query(AuditRecord).filter(AuditRecord.order_id.in_(test_ids)).delete()
        for oid in test_ids:
            ord_rec = db.query(OrderRecord).filter(OrderRecord.order_id == oid).first()
            if not ord_rec:
                ord_rec = OrderRecord(
                    order_id=oid,
                    user_id="default_user",
                    product_id="prod_00001",
                    amount_inr=15000.0,
                    status="delivered",
                    delivery_status="DELIVERED",
                    resolution_status="CLAIM_EVALUATED",
                    razorpay_payment_id="pay_captured_order_2001"
                )
                db.add(ord_rec)
            else:
                ord_rec.razorpay_payment_id = "pay_captured_order_2001"
                ord_rec.resolution_status = "CLAIM_EVALUATED"
                ord_rec.delivery_status = "DELIVERED"
        db.commit()

    import hmac, hashlib, uuid, time
    from core.config import settings

    def _seed_eval(order_id: str, policy_id: str):
        eval_id = f"eval_{uuid.uuid4().hex[:12]}"
        eval_secret = getattr(settings, "HMAC_SECRET_KEY", None) or getattr(settings, "SECRET_KEY", "agentic-commerce-resolution-secret-key-32b")
        eval_data = f"{eval_id}:{order_id}:APPROVED:{policy_id}:15000.0:16500.0"
        eval_hmac = hmac.new(eval_secret.encode("utf-8"), eval_data.encode("utf-8"), hashlib.sha256).hexdigest()
        retention_service.record_claim_evaluation({
            "evaluation_id": eval_id,
            "order_id": order_id,
            "user_id": "default_user",
            "reconciled_decision": "APPROVED",
            "matched_policy_id": policy_id,
            "days_since_delivery": 5,
            "eligible_actions": {
                "REFUND": {"eligible": True, "refund_amount_inr": 15000.0},
                "STORE_CREDIT": {"eligible": True, "total_credit_inr": 16500.0},
                "UPSELL_EXCHANGE": {"eligible": True, "options": []}
            },
            "created_at": time.time(),
            "evaluation_hmac": eval_hmac
        })

    _seed_eval("order_test_2001", "pol_war_003")
    _seed_eval("order_test_2002", "pol_ups_006")
    _seed_eval("order_test_2003", "pol_crd_007")

    # 1. Test Refund
    ref_res = retention_service.execute_resolution(
        order_id="order_test_2001",
        product_id="prod_00001",
        action_type="REFUND",
        claim_reason="Defective cooling fan",
        matched_policy_id="pol_war_003"
    )
    assert ref_res["success"] is True
    assert ref_res["action_executed"] == "REFUND"
    assert "audit_id" in ref_res
    
    mock_issue_refund.assert_called()
    mock_release_lock.assert_called()

    # 2. Test Upsell Exchange Payment Link
    upsell_res = retention_service.execute_resolution(
        order_id="order_test_2002",
        product_id="prod_00001",
        action_type="UPSELL_EXCHANGE",
        claim_reason="Upgrading to Enterprise Edge Gateway",
        matched_policy_id="pol_ups_006",
        exchange_product_id="prod_00002"
    )
    assert upsell_res["success"] is True
    assert upsell_res["action_executed"] == "UPSELL_EXCHANGE"
    assert "payment_link_id" in upsell_res["details"]

    # 3. Test Store Credit
    crd_res = retention_service.execute_resolution(
        order_id="order_test_2003",
        product_id="prod_00001",
        action_type="STORE_CREDIT",
        claim_reason="Opted for 110% store credit",
        matched_policy_id="pol_crd_007"
    )
    assert crd_res["success"] is True
    assert crd_res["action_executed"] == "STORE_CREDIT"
    assert crd_res["details"]["voucher_code"].startswith("RZP-CRD-")

    # 4. Verify Audit Trail Persistence
    trail = retention_service.get_audit_trail(limit=10)
    assert len(trail) >= 3
    print("[OK] Bounded Resolution Actions & Audit Logging Passed.")


def run_all_tests():
    print("\n==================================================")
    print("   RUNNING RETENTION SERVICE & POLICY RAG SUITE   ")
    print("==================================================\n")
    test_policy_vector_store_indexing()
    test_evaluate_claim_approved_warranty()
    test_evaluate_claim_rejected_water_damage()
    test_execute_resolution_actions()
    print("\n==================================================")
    print("   ALL TESTS PASSED SUCCESSFULLY (4/4)   ")
    print("==================================================\n")


if __name__ == "__main__":
    run_all_tests()

