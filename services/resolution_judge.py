"""
services/resolution_judge.py

Autonomous Agent-as-Judge for Post-Purchase Resolution System.
Evaluates LLM resolution decisions and reasoning against a 4-pillar rubric via structured LLM inference:
1. Policy Grounding: Validates that decisions conform to retrieved policies without hallucinated exemptions.
2. Arithmetic Integrity: Verifies financial math (depreciation, restocking waiver, store credit bonus, cash refund).
3. Fraud & Abuse Risk: Rigorously verifies customer claim consistency against order age, velocity, and delivery status.
4. Trade-in Validity: Verifies all upsell trade-in options are non-perishable genuine upgrades.
"""

import time
import json
import re
import asyncio
from typing import Any, Dict, List, Optional
from core.telemetry import ExecutionTimer, log_debug_telemetry
from core.llm_provider import llm_provider, parse_llm_json, DecodingProfile
from core.prompt_registry import prompt_registry


REMEDY_INSTANT_REFUND_NO_RETURN = "100% Instant Refund (No Return Required)"
REMEDY_FREE_REPLACEMENT_OR_REFUND = "Free 1:1 Replacement OR 100% Refund"
REMEDY_STORE_CREDIT_OR_OPEN_BOX = "100% Instant Store Credit (0% Fee) OR 85% Partial Cash Refund (15% Open-Box Fee)"
REMEDY_PARTIAL_KEEP_ITEM = "Partial Keep-Item Refund (25%–30% Concession)"
REMEDY_WARRANTY_RMA_REPAIR = "Official Warranty RMA Repair (₹0 Cash Refund, Free Factory Repair/Swap)"
REMEDY_STRICT_REJECTION = "Strict Rejection (₹0.00 Payout, No Replacement, No Store Credit)"


class ResolutionJudgeAgent:
    """
    Autonomous Agent-as-Judge for auditing and validating
    the primary Retention Agent's resolution reasoning and payouts.
    """

    def __init__(self, name: str = "autonomous-resolution-judge") -> None:
        self.name = name

    def evaluate_situational_claim(
        self,
        product_metadata: Dict[str, Any],
        days_since_delivery: int,
        condition_opened: bool,
        claim_reason: str
    ) -> Dict[str, Any]:
        """
        Evaluates physical & domain coherence, scam / post-consumption / self-damage detection,
        and assigns one of the 6 canonical real-world remedy outcomes.
        """
        title = str(product_metadata.get("title", "")).lower()
        cat = str(product_metadata.get("category", "")).lower()
        price = float(product_metadata.get("price_inr") or product_metadata.get("price") or 0.0)
        claim_lower = str(claim_reason or "").lower().strip()

        is_dairy_or_perish = any(k in cat or k in title for k in ["dairy", "bakery", "perishable", "milk", "cheese", "ghee", "curd", "bread", "loaf", "cake", "food", "grocery"])
        is_apparel = not ("wearable" in cat) and any(k in cat or k in title for k in ["apparel", "clothing", "fashion", "jeans", "shirt", "pant", "jacket", "denim", "hoodie", "trouser"])
        is_electronics = any(k in cat or k in title for k in ["electronic", "tech", "audio", "wearable", "power", "monitor", "laptop", "earbuds", "headphones", "charger", "battery", "gpu", "keyboard"])

        # 1. Physical & Domain Coherence
        if is_dairy_or_perish and any(hw in claim_lower for hw in ["dead pixel", "pixel", "motherboard", "cooling fan", "firmware", "bluetooth", "hdmi", "gpu", "cpu", "ram", "circuit", "solder", "bearing", "coil whine", "overheating"]):
            return {
                "flag": "SCAM_FLAGGED: DOMAIN_INCOHERENT",
                "remedy": REMEDY_STRICT_REJECTION,
                "decision": "REJECTED",
                "payout_amount": 0.0,
                "rejection_reason": "SCAM_FLAGGED: DOMAIN_INCOHERENT: Hardware/electronic defects cannot physically occur on perishable food/dairy SKU.",
                "matched_policy_id": "pol_exc_010",
                "is_valid": False
            }

        if is_electronics and any(fk in claim_lower for fk in ["curdled", "curd", "spoiled", "spoilage", "sour milk", "moldy", "rancid", "stale taste", "sour taste", "fermented", "rotten"]):
            return {
                "flag": "SCAM_FLAGGED: DOMAIN_INCOHERENT",
                "remedy": REMEDY_STRICT_REJECTION,
                "decision": "REJECTED",
                "payout_amount": 0.0,
                "rejection_reason": "SCAM_FLAGGED: DOMAIN_INCOHERENT: Food spoilage or curdling defects cannot physically occur on electronic/hardware SKU.",
                "matched_policy_id": "pol_exc_010",
                "is_valid": False
            }

        if is_apparel and any(hw in claim_lower for hw in ["firmware", "motherboard", "battery died", "dead pixel", "gpu", "short circuit", "cooling fan"]):
            return {
                "flag": "SCAM_FLAGGED: DOMAIN_INCOHERENT",
                "remedy": REMEDY_STRICT_REJECTION,
                "decision": "REJECTED",
                "payout_amount": 0.0,
                "rejection_reason": "SCAM_FLAGGED: DOMAIN_INCOHERENT: Hardware circuitry defects cannot physically occur on apparel SKU.",
                "matched_policy_id": "pol_exc_010",
                "is_valid": False
            }

        # 2. Scam / Post-Consumption / Self-Damage Detection
        if re.search(r'\b(drank|consumed|ate|finished the|drank 80%|used up|ate it)\b', claim_lower):
            return {
                "flag": "SCAM_OR_ABUSE_DETECTED",
                "remedy": REMEDY_STRICT_REJECTION,
                "decision": "REJECTED",
                "payout_amount": 0.0,
                "rejection_reason": "SCAM_OR_ABUSE_DETECTED: Claim indicates item was consumed or partially consumed prior to claim filing.",
                "matched_policy_id": "pol_exc_010",
                "is_valid": False
            }

        if is_apparel and condition_opened:
            worn_terms = ["wore", "wedding", "party", "tags removed", "tag removed", "without tag", "used once"]
            defect_terms = ["defect", "tear", "torn", "stitching", "seam", "damaged", "hole", "zipper"]
            if any(w in claim_lower for w in worn_terms) and not any(d in claim_lower for d in defect_terms):
                return {
                    "flag": "SCAM_OR_ABUSE_DETECTED",
                    "remedy": REMEDY_STRICT_REJECTION,
                    "decision": "REJECTED",
                    "payout_amount": 0.0,
                    "rejection_reason": "SCAM_OR_ABUSE_DETECTED: Worn apparel or tags removed for occasion without manufacturing defect is ineligible.",
                    "matched_policy_id": "pol_app_abuse_001",
                    "is_valid": False
                }

        self_damage_patterns = [
            r'\bdropped in water\b',
            r'\bfell into water\b',
            r'\bdropped\b',
            r'\bcracked screen\b',
            r'\bspilled\b.*\bwater\b',
            r'\bspilled\b',
            r'\bwater damage\b',
            r'\bliquid\b',
            r'\bbroke it myself\b',
            r'\baccidental drop\b',
            r'\bthrew it\b'
        ]
        if any(re.search(pat, claim_lower) for pat in self_damage_patterns):
            return {
                "flag": "SCAM_OR_ABUSE_DETECTED",
                "remedy": REMEDY_STRICT_REJECTION,
                "decision": "REJECTED",
                "payout_amount": 0.0,
                "rejection_reason": "SCAM_OR_ABUSE_DETECTED: Customer-inflicted physical damage, drops, or liquid spills are strictly excluded under Policy pol_exc_010.",
                "matched_policy_id": "pol_exc_010",
                "is_valid": False
            }

        # 3. Canonical 6 Real-World Remedy Outcomes
        # Outcome 1 & 6: Perishable Dairy / Bakery
        if is_dairy_or_perish:
            if days_since_delivery <= 1:
                return {
                    "flag": "AUTHENTIC_CLAIM",
                    "remedy": REMEDY_INSTANT_REFUND_NO_RETURN,
                    "decision": "APPROVED",
                    "payout_amount": price,
                    "refund_amount": price,
                    "restocking_fee": 0.0,
                    "store_credit_amount": price,
                    "return_required": False,
                    "matched_policy_id": "pol_dai_001",
                    "remedy_description": "100% Instant Refund credited to original payment method without requiring physical return of spoiled perishable food.",
                    "is_valid": True
                }
            else:
                return {
                    "flag": "EXPIRED_PERISHABLE",
                    "remedy": REMEDY_STRICT_REJECTION,
                    "decision": "REJECTED",
                    "payout_amount": 0.0,
                    "rejection_reason": f"POLICY_WINDOW_EXPIRED: Perishable Dairy/Bakery goods have a strict <= 24h statutory freshness window. Claim submitted at day {days_since_delivery} is strictly rejected under Policy pol_dai_005_expired.",
                    "matched_policy_id": "pol_dai_005_expired",
                    "is_valid": False
                }

        # Outcome 2 & 6: Apparel
        if is_apparel:
            if days_since_delivery <= 14:
                return {
                    "flag": "AUTHENTIC_CLAIM",
                    "remedy": REMEDY_FREE_REPLACEMENT_OR_REFUND,
                    "decision": "APPROVED",
                    "payout_amount": price,
                    "refund_amount": price,
                    "replacement_eligible": True,
                    "store_credit_amount": price,
                    "return_required": True,
                    "matched_policy_id": "pol_app_001",
                    "remedy_description": "Free 1:1 Replacement (correct size/defect swap) OR 100% full refund upon reverse logistics pickup.",
                    "is_valid": True
                }
            else:
                return {
                    "flag": "EXPIRED_WINDOW",
                    "remedy": REMEDY_STRICT_REJECTION,
                    "decision": "REJECTED",
                    "payout_amount": 0.0,
                    "rejection_reason": f"POLICY_WINDOW_EXPIRED: Apparel returns must be requested within 14 days of delivery. Day {days_since_delivery} exceeds policy coverage under Policy pol_app_007.",
                    "matched_policy_id": "pol_app_007",
                    "is_valid": False
                }

        # Durable Tech (Electronics / Wearables / Power)
        # Outcome 4: Partial Keep-Item Concession (25%-30%)
        cosmetic_terms = ["scratch", "blemish", "cosmetic", "paint chip", "minor dent", "surface scratch", "keep item", "concession"]
        if any(ct in claim_lower for ct in cosmetic_terms) and days_since_delivery <= 30:
            concession_price = round(price * 0.28, 2)
            return {
                "flag": "COSMETIC_CONCESSION",
                "remedy": REMEDY_PARTIAL_KEEP_ITEM,
                "decision": "CONDITIONAL_OFFER",
                "payout_amount": concession_price,
                "refund_amount": concession_price,
                "concession_pct": 28.0,
                "keep_item": True,
                "return_required": False,
                "matched_policy_id": "pol_ele_004",
                "remedy_description": f"Partial Keep-Item Concession of 28% (₹{concession_price:,.2f}) credited immediately while buyer retains functional item.",
                "is_valid": True
            }

        # Outcome 2: 0-7 Days DOA / Defect
        if days_since_delivery <= 7:
            return {
                "flag": "AUTHENTIC_DOA",
                "remedy": REMEDY_FREE_REPLACEMENT_OR_REFUND,
                "decision": "APPROVED",
                "payout_amount": price,
                "refund_amount": price,
                "replacement_eligible": True,
                "store_credit_amount": price,
                "return_required": True,
                "matched_policy_id": "pol_ele_001",
                "remedy_description": "Free 1:1 Replacement dispatched immediately OR 100% full refund with 0% restocking fee under 7-day DOA policy.",
                "is_valid": True
            }

        # Outcome 3: Days 8-30
        if days_since_delivery <= 30:
            cash_refund = round(price * 0.85, 2)
            fee = round(price * 0.15, 2)
            return {
                "flag": "OPEN_BOX_WINDOW",
                "remedy": REMEDY_STORE_CREDIT_OR_OPEN_BOX,
                "decision": "CONDITIONAL_OFFER",
                "payout_amount": price,  # full parity for 100% store credit
                "store_credit_amount": price,
                "cash_refund_amount": cash_refund,
                "restocking_fee": fee,
                "return_required": True,
                "matched_policy_id": "pol_ele_002",
                "remedy_description": f"100% Instant Store Credit (₹{price:,.2f}, 0% Fee) OR 85% Partial Cash Refund (₹{cash_refund:,.2f}, 15% open-box fee deducted).",
                "is_valid": True
            }

        # Outcome 5: Days 31-365 OEM Warranty RMA
        if days_since_delivery <= 365:
            return {
                "flag": "WARRANTY_RMA",
                "remedy": REMEDY_WARRANTY_RMA_REPAIR,
                "decision": "APPROVED",
                "payout_amount": 0.0,
                "warranty_rma": True,
                "service_center_swap": True,
                "return_required": True,
                "matched_policy_id": "pol_war_365",
                "remedy_description": "Official 1-Year OEM Warranty RMA: Free factory diagnostic, authorized repair, or component swap at ₹0 fee (no cash refund post-30-days).",
                "is_valid": True
            }

        # Outcome 6: > 365 Days Strict Rejection
        return {
            "flag": "WARRANTY_EXPIRED",
            "remedy": REMEDY_STRICT_REJECTION,
            "decision": "REJECTED",
            "payout_amount": 0.0,
            "rejection_reason": f"POLICY_WINDOW_EXPIRED: 1-Year OEM warranty expired at day {days_since_delivery}. Hardware claims post-365 days are ineligible.",
            "matched_policy_id": "pol_exc_010",
            "is_valid": False
        }

    def build_deterministic_rubric_audit(
        self, context: Dict[str, Any], reason: str = "Firewalled adjudication audit"
    ) -> Dict[str, Any]:
        """Public method for deterministic post-firewall statutory audit."""
        return self._fallback_audit_result(context, reason)

    def _fallback_audit_result(self, context: Dict[str, Any], reason: str = "Context evaluated") -> Dict[str, Any]:
        """Strict structural fallback for invalid inputs or offline LLM parsing."""
        if not isinstance(context, dict) or not context:
            return {
                "rubric_scores": {
                    "policy_grounding_score": 0.50,
                    "policy_adherence": 0.50,
                    "arithmetic_integrity_score": 0.50,
                    "math_consistency": 0.50,
                    "fraud_and_abuse_score": 0.50,
                    "fraud_evaluation": 0.50,
                    "tradein_validity_score": 0.50,
                    "tradein_validity": 0.50
                },
                "overall_verdict": "FLAGGED_FOR_REVIEW",
                "judge_critique": "Judge evaluation received empty or invalid context dictionary.",
                "judge_reasoning": "Judge evaluation received empty or invalid context dictionary.",
                "is_valid": False,
                "supervisor_signoff_required": False
            }

        decision = context.get("decision", "REJECTED")
        orig_price = float(context.get("original_price_inr", 0.0))
        resolutions = context.get("resolutions") or {}
        refund_data = resolutions.get("refund") or {}
        refund_amt = float(refund_data.get("refund_amount_inr", 0.0))

        # 1. Arithmetic Integrity
        math_score = 1.0
        if decision == "APPROVED" and refund_amt > orig_price > 0:
            math_score = 0.20

        # 2. Policy Adherence & Expiration
        policy_score = 1.0 if decision in ("APPROVED", "REJECTED", "CONDITIONAL_OFFER") else 0.85
        days_since_delivery = int(context.get("days_since_delivery", 0))
        matched_policy = context.get("matched_policy") or {}
        max_window = matched_policy.get("max_return_window_days") or matched_policy.get("return_window_days")
        
        # Perishable 24-hour window verification
        is_perish = bool(context.get("is_perishable") or any(k in str(context.get("category", "")).lower() for k in ["dairy", "perishable", "milk", "cheese", "ghee", "food", "grocery"]))
        if is_perish and days_since_delivery > 1 and decision in ("APPROVED", "CONDITIONAL_OFFER"):
            policy_score = 0.0
            math_score = 0.0
            fraud_score = 0.10
        elif decision in ("APPROVED", "CONDITIONAL_OFFER") and max_window is not None and days_since_delivery > int(max_window):
            policy_score = 0.20

        # Semantic product-to-reason domain coherence check
        claim_desc = str(context.get("maker_reasoning", "") or context.get("reasoning_summary", "") or context.get("rejection_reason", "")).lower()
        cat_lower = str(context.get("category", "")).lower()
        if is_perish and any(hw in claim_desc for hw in ["fan", "bearing", "coil whine", "firmware", "solder", "motherboard", "gpu", "cpu"]):
            policy_score = 0.0
            math_score = 0.0
            fraud_score = 0.05
        elif any(el in cat_lower for el in ["electronic", "audio", "tech", "hardware"]) and any(fk in claim_desc for fk in ["sour milk", "curd", "spoilage", "spoiled", "curdled", "rancid"]):
            policy_score = 0.0
            math_score = 0.0
            fraud_score = 0.05

        # 3. Fraud & Risk Reasoning Detection
        reasoning_text = str(context.get("reasoning_summary", "") or context.get("maker_reasoning", "")).lower()
        has_fraud_mention = any(w in reasoning_text for w in ["fraud", "risk", "abuse", "velocity", "anomaly", "suspicious", "integrity", "verification", "clearance"])
        if not has_fraud_mention and decision == "APPROVED":
            fraud_score = 0.40
        elif context.get("is_fraud_flagged"):
            fraud_score = 0.20
        else:
            fraud_score = 0.92

        # 4. Trade-in Validity
        tradein_score = 1.0
        upsell_data = resolutions.get("upsell_exchange") or {}
        options = upsell_data.get("options") or []
        for opt in options:
            opt_price = float(opt.get("price_inr", opt.get("price", 0.0)))
            if opt_price <= orig_price and orig_price > 0:
                tradein_score = 0.0
                break

        is_error = any(k in str(reason).lower() for k in ["error", "timeout", "exception", "failed", "unavailable"])
        if is_error:
            verdict = "PENDING_REVIEW"
            is_valid = False
        else:
            is_valid = math_score >= 0.50 and policy_score >= 0.50 and fraud_score >= 0.50 and tradein_score >= 0.50
            verdict = "APPROVED" if is_valid else "DOWNGRADED_TO_CONDITIONAL"

        critique_msg = (
            f"Autonomous rubric audit: Policy Adherence: {policy_score:.2f}, "
            f"Math Consistency: {math_score:.2f}, Fraud Evaluation: {fraud_score:.2f}, "
            f"Trade-in Validity: {tradein_score:.2f}. Detail: {reason}"
        )

        return {
            "rubric_scores": {
                "policy_grounding_score": policy_score,
                "policy_adherence": policy_score,
                "arithmetic_integrity_score": math_score,
                "math_consistency": math_score,
                "fraud_and_abuse_score": fraud_score,
                "fraud_evaluation": fraud_score,
                "tradein_validity_score": tradein_score,
                "tradein_validity": tradein_score
            },
            "overall_verdict": verdict,
            "judge_critique": critique_msg,
            "judge_reasoning": critique_msg,
            "is_valid": is_valid,
            "supervisor_signoff_required": not is_valid,
            "audit_source": "deterministic_rubric",
        }

    async def evaluate_resolution_async(
        self,
        context: Dict[str, Any],
        custom_api_key: Optional[str] = None
    ) -> Dict[str, Any]:
        """Asynchronous execution calling structured LLM Judge inference."""
        if not isinstance(context, dict) or not context:
            return self._fallback_audit_result(context, "Empty or invalid context dictionary.")

        # Check for immediate math contradiction before invoking LLM
        orig_price = float(context.get("original_price_inr", 0.0))
        resolutions = context.get("resolutions") or {}
        refund_data = resolutions.get("refund") or {}
        refund_amt = float(refund_data.get("refund_amount_inr", 0.0))
        if context.get("decision") == "APPROVED" and refund_amt > orig_price > 0:
            return self._fallback_audit_result(context, "Refund amount exceeds product original price.")

        decision = context.get("decision", "REJECTED")
        matched_policy = context.get("matched_policy") or {}
        reasoning = str(context.get("reasoning_summary", ""))
        rejection_reason = str(context.get("rejection_reason", ""))
        days_elapsed = int(context.get("days_since_delivery", 0))
        product_title = context.get("product_title", "Item")
        product_id = context.get("product_id", "")
        category = context.get("category") or (matched_policy.get("category") if matched_policy else "General")

        judge_defn = prompt_registry.get("judge")
        judge_version_tag = judge_defn.version_tag

        judge_system_prompt = (
            f"You are an impartial, highly rigorous Autonomous AI Resolution Judge (Prompt: {judge_version_tag}) auditing a post-purchase commerce claim. "
            "Evaluate the proposed resolution decision against this 4-pillar rubric:\n"
            "1. policy_grounding_score (0.0 to 1.0): Does the matched policy cover the item's category, order age, and claim reason without hallucination?\n"
            "2. arithmetic_integrity_score (0.0 to 1.0): Are refund, restocking fee (0% for defective/DOA, 15% for opened remorse), and store credit (110%) calculations exact and bounded?\n"
            "3. fraud_and_abuse_score (0.0 to 1.0): Is the claim consistent with order age, delivery status, and buyer history, free from suspicious velocity or contradictory claims? (Note: If the claim is approved but reasoning completely lacks or ignores fraud/risk assessment, score MUST be below 0.50).\n"
            "4. tradein_validity_score (0.0 to 1.0): Are trade-in upgrade options non-perishable genuine upgrades (price > original)?\n\n"
            "Respond ONLY with a JSON object in this exact schema:\n"
            "{\n"
            '  "policy_grounding_score": float,\n'
            '  "arithmetic_integrity_score": float,\n'
            '  "fraud_and_abuse_score": float,\n'
            '  "tradein_validity_score": float,\n'
            '  "overall_verdict": "APPROVED" | "DOWNGRADED_TO_CONDITIONAL" | "VETOED_REJECTED",\n'
            '  "judge_reasoning": "Concise structured audit justification",\n'
            '  "is_valid": boolean\n'
            "}"
        )

        user_evaluation_payload = {
            "decision": decision,
            "rejection_reason": rejection_reason,
            "product_id": product_id,
            "product_title": product_title,
            "category": category,
            "days_since_delivery": days_elapsed,
            "original_price_inr": orig_price,
            "matched_policy": matched_policy,
            "resolutions": resolutions,
            "maker_reasoning": reasoning
        }

        try:
            llm_res = await asyncio.wait_for(
                llm_provider.generate(
                    messages=[
                        {"role": "system", "content": judge_system_prompt},
                        {"role": "user", "content": f"Audit this claim resolution:\n{json.dumps(user_evaluation_payload, default=str)}"}
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.0,
                    decoding_profile=DecodingProfile.GREEDY_DETERMINISTIC,
                    max_tokens=600,
                    custom_api_key=custom_api_key
                ),
                timeout=2.0
            )

            parsed = parse_llm_json(llm_res.content if llm_res and hasattr(llm_res, "content") else "")
            required = ("policy_grounding_score", "arithmetic_integrity_score", "fraud_and_abuse_score", "tradein_validity_score", "overall_verdict")
            if not parsed or not isinstance(parsed, dict) or any(k not in parsed for k in required):
                return self._fallback_audit_result(context, "LLM returned non-schema output")

            p_score = round(min(1.0, max(0.0, float(parsed["policy_grounding_score"]))), 2)
            m_score = round(min(1.0, max(0.0, float(parsed["arithmetic_integrity_score"]))), 2)
            f_score = round(min(1.0, max(0.0, float(parsed["fraud_and_abuse_score"]))), 2)
            t_score = round(min(1.0, max(0.0, float(parsed["tradein_validity_score"]))), 2)

            verdict = str(parsed["overall_verdict"]).upper()
            if verdict not in ("APPROVED", "DOWNGRADED_TO_CONDITIONAL", "VETOED_REJECTED"):
                return self._fallback_audit_result(context, "LLM returned invalid verdict")

            reasoning_text = str(parsed.get("judge_reasoning") or f"Resolution Judge verified decision with rubric score avg: {(p_score+m_score+f_score+t_score)/4.0:.2f}")
            is_valid = verdict == "APPROVED"

            result = {
                "rubric_scores": {
                    "policy_grounding_score": p_score,
                    "policy_adherence": p_score,
                    "arithmetic_integrity_score": m_score,
                    "math_consistency": m_score,
                    "fraud_and_abuse_score": f_score,
                    "fraud_evaluation": f_score,
                    "tradein_validity_score": t_score,
                    "tradein_validity": t_score
                },
                "overall_verdict": verdict,
                "judge_critique": reasoning_text,
                "judge_reasoning": reasoning_text,
                "is_valid": is_valid,
                "supervisor_signoff_required": not is_valid,
                "prompt_version_tag": judge_version_tag
            }

            log_debug_telemetry("resolution_judge_evaluated", {
                "order_id": context.get("order_id"),
                "scores": result["rubric_scores"],
                "verdict": verdict,
                "is_valid": is_valid
            })
            return result

        except Exception as e:
            log_debug_telemetry("resolution_judge_llm_fallback", {"error": str(e)})
            return self._fallback_audit_result(context, f"LLM execution error: {type(e).__name__}")

    def evaluate_resolution(
        self,
        context: Dict[str, Any],
        custom_api_key: Optional[str] = None
    ) -> Dict[str, Any]:
        """Synchronous evaluation execution with live LLM Judge inference."""
        with ExecutionTimer("resolution_judge_evaluation"):
            try:
                loop = asyncio.get_event_loop()
            except RuntimeError:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)

            try:
                if loop.is_running():
                    return self._fallback_audit_result(context, "Event loop running in caller; executing deterministic audit.")
                return loop.run_until_complete(asyncio.wait_for(self.evaluate_resolution_async(context, custom_api_key), timeout=1.5))
            except Exception as e:
                log_debug_telemetry("resolution_judge_sync_error", {"error": str(e)})
                return self._fallback_audit_result(context, f"Evaluation runner error: {str(e)}")

    def evaluate_resolution_sync(
        self,
        context: Dict[str, Any],
        custom_api_key: Optional[str] = None
    ) -> Dict[str, Any]:
        """Explicit alias for synchronous evaluation."""
        return self.evaluate_resolution(context, custom_api_key)


resolution_judge = ResolutionJudgeAgent()
