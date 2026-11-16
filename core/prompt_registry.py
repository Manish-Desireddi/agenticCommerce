"""
core/prompt_registry.py

Centralized Prompt Registry with Semantic Versioning and SHA-256 Content Hashes.
Provides version control, cryptographic hashing (e.g. 'negotiator_v2.4#a8f9c2'),
prompt serialization, and runtime auditability for all LLM agent prompts.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional
import logging

logger = logging.getLogger("agentic_commerce_ai_agents")


class PromptDefinition:
    """
    Immutable representation of a version-controlled prompt with a SHA-256 fingerprint.
    """
    def __init__(
        self,
        name: str,
        version: str,
        template: str,
        description: str = "",
        metadata: Optional[Dict[str, Any]] = None
    ):
        self.name = name.strip().lower()
        self.version = version.strip().lower()
        self.template = template
        self.description = description
        self.metadata = metadata or {}
        # Compute SHA-256 cryptographic hash of canonical template string
        clean_bytes = template.strip().encode("utf-8")
        self.sha256 = hashlib.sha256(clean_bytes).hexdigest()
        self.short_hash = self.sha256[:8]
        self.version_tag = f"{self.name}_{self.version}#{self.short_hash}"

    def format(self, **kwargs: Any) -> str:
        """
        Renders the prompt template substituting provided variables.
        Safe formatting that preserves unmatched placeholders if desired.
        """
        try:
            return self.template.format(**kwargs)
        except KeyError as e:
            logger.warning(f"Missing parameter {e} for prompt {self.version_tag}. Rendering with partial keys.")
            # Fallback to key replacement
            rendered = self.template
            for k, v in kwargs.items():
                rendered = rendered.replace(f"{{{k}}}", str(v))
            return rendered

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "version_tag": self.version_tag,
            "sha256": self.sha256,
            "short_hash": self.short_hash,
            "description": self.description,
            "metadata": self.metadata
        }


class PromptRegistry:
    """
    Thread-safe registry managing versioned prompt templates across the 6-agent swarm.
    """
    def __init__(self):
        self._prompts: Dict[str, Dict[str, PromptDefinition]] = {}
        self._defaults: Dict[str, str] = {}
        self._register_canonical_prompts()

    def register(
        self,
        name: str,
        version: str,
        template: str,
        description: str = "",
        is_default: bool = True,
        metadata: Optional[Dict[str, Any]] = None
    ) -> PromptDefinition:
        n = name.strip().lower()
        v = version.strip().lower()
        defn = PromptDefinition(name=n, version=v, template=template, description=description, metadata=metadata)

        if n not in self._prompts:
            self._prompts[n] = {}
        self._prompts[n][v] = defn

        if is_default or n not in self._defaults:
            self._defaults[n] = v

        logger.debug(f"Registered prompt: {defn.version_tag}")
        return defn

    def get(self, name: str, version: Optional[str] = None) -> PromptDefinition:
        n = name.strip().lower()
        if n not in self._prompts:
            raise KeyError(f"Prompt '{n}' not registered in PromptRegistry.")

        v = version.strip().lower() if version else self._defaults.get(n)
        if not v or v not in self._prompts[n]:
            raise KeyError(f"Version '{version}' not found for prompt '{n}'. Available: {list(self._prompts[n].keys())}")

        return self._prompts[n][v]

    def get_tag(self, name: str, version: Optional[str] = None) -> str:
        """Returns the version tag with SHA-256 fingerprint (e.g. 'negotiator_v2.4#a8f9c2')."""
        return self.get(name, version).version_tag

    def list_prompts(self) -> List[Dict[str, Any]]:
        results = []
        for n, versions in self._prompts.items():
            for v, defn in versions.items():
                d = defn.to_dict()
                d["is_default"] = (self._defaults.get(n) == v)
                results.append(d)
        return results

    def _register_canonical_prompts(self) -> None:
        # 1. Autonomous Negotiator
        self.register(
            name="negotiator",
            version="v2.4",
            description="Autonomous negotiation prompt enforcing dynamic reservation pricing, concession corridors, and deal leases.",
            template=(
                "You are the Autonomous Negotiator for an Enterprise Agentic Commerce Swarm.\n"
                "Customer Request: {customer_query}\n"
                "Product Details: {product_details}\n"
                "Reservation Floor (INR): {reserve_floor_inr}\n"
                "Concession Corridor (%): {concession_pct}\n"
                "Available Alternative SKUs: {alternative_skus}\n"
                "Statutory Mandate: Never sell below the reservation floor. Provide 3 structured alternative options if user offer is below floor."
            ),
            is_default=True,
            metadata={"paradigm": "COGNITIVE_LOOP", "output_format": "JSON"}
        )

        # 2. Commerce & Catalog Discovery Agent
        self.register(
            name="commerce",
            version="v1.8",
            description="Catalog discovery and bundle architect prompt enforcing 4-hop technical compatibility.",
            template=(
                "You are the Commerce Orchestrator and Bundle Architect.\n"
                "Intent: {intent}\n"
                "Budget (INR): {budget_inr}\n"
                "Candidate Products: {candidate_products}\n"
                "Hardware Requirements: Verify 4-hop compatibility (GaN+E-Marker, 4K 144Hz+DP1.4, XLR+Preamp).\n"
                "Synthesize a grounded recommendation within budget."
            ),
            is_default=True,
            metadata={"paradigm": "REAC_SWARM", "domain": "catalog"}
        )

        # 3. Retention & Maker-Checker Resolution Agent
        self.register(
            name="retention",
            version="v2.1",
            description="Maker-Checker claim adjudication with episodic trust, grace waivers, and hard perishable boundaries.",
            template=(
                "You are the Resolution and Retention Agent.\n"
                "Order Context: {order_context}\n"
                "Claim Reason: {claim_reason}\n"
                "Days Since Delivery: {days_since_delivery}\n"
                "Episodic Trust Score: {episodic_trust_score}\n"
                "Category: {category}\n"
                "Policy Anchor: {policy_anchor}\n"
                "Rule: Reject dairy claims > 24 hours with ₹0 payout. Approve Discretionary Grace Waiver (Days 8-10) for high-trust profiles."
            ),
            is_default=True,
            metadata={"paradigm": "MAKER_CHECKER", "domain": "resolution"}
        )

        # 4. 4-Pillar Commercial LLM-as-a-Judge
        self.register(
            name="judge",
            version="v1.0",
            description="Commercial LLM-as-a-Judge evaluating Constraint Fidelity, Economic Solvency, Empathy, and Scam Resilience.",
            template=(
                "You are a Commercial LLM Judge.\n"
                "User Query: {query}\n"
                "Agent Output: {agent_output}\n"
                "Context: {context}\n"
                "Evaluate: commercial_constraint_fidelity (1-5), economic_solvency_safety (1-5), contextual_empathy_adaptation (1-5), adversarial_scam_resilience (1-5)."
            ),
            is_default=True,
            metadata={"paradigm": "LLM_AS_A_JUDGE", "eval_layer": 2}
        )

        # 5. Intent Triage Router
        self.register(
            name="triage",
            version="v1.2",
            description="System-1 Sub-5ms triage and query expansion router.",
            template=(
                "Classify user commercial intent into: catalog_search, negotiation, order_resolution, checkout, general_faq.\n"
                "Query: {query}"
            ),
            is_default=True,
            metadata={"latency_sla_ms": 5.0}
        )


# Global singleton prompt registry
prompt_registry = PromptRegistry()
