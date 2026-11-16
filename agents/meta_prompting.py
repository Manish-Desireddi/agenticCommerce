import hashlib
import json
from collections import OrderedDict
from typing import Dict, Any, List, Optional
from core.telemetry import ExecutionTimer, log_debug_telemetry

MAX_CACHE_SIZE = 256


class DynamicMetaPromptEngine:
    """
    Dynamically generates task-tailored agent personas, system instructions,
    and constraints deterministically in < 1ms with zero cross-user context poisoning.
    """

    def __init__(self, max_cache_size: int = MAX_CACHE_SIZE) -> None:
        self.max_cache_size = max_cache_size
        self._prompt_cache: OrderedDict[str, str] = OrderedDict()

    def _get_cache_key(self, role: str, active_constraints: Dict[str, Any]) -> str:
        constraints_str = json.dumps(active_constraints, sort_keys=True)
        raw_key = f"{role}:{constraints_str}"
        return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

    def _synthesize_base_template(self, role: str, active_constraints: Dict[str, Any]) -> str:
        """
        Synthesizes the base role instructions and policy constraints deterministically in < 1ms.
        """
        persona = f"You are an autonomous enterprise AI specialist acting as '{role}'."
        objectives = [
            f"Fulfill the objectives implied by your role: {role}.",
            "Extract and synthesize data from the provided context snippets.",
            "Ensure decisions adhere strictly to all active policy constraints."
        ]
        if active_constraints:
            constraint_list = ", ".join(f"{k}={v}" for k, v in active_constraints.items())
            objectives.append(f"Strictly enforce these constraints: {constraint_list}")

        objectives_text = "\n".join([f"- {obj}" for obj in objectives])
        base_template = (
            f"{persona}\n"
            f"Specialist Directives:\n{objectives_text}\n"
            f"Output Rule: Be extremely concise, structured, and avoid conversational filler."
        )
        return base_template

    async def generate_subagent_prompt(
        self,
        role: str,
        user_intent: str,
        active_constraints: Dict[str, Any],
        context_snippets: List[str]
    ) -> str:
        with ExecutionTimer(f"meta_prompt_gen_{role}"):
            cache_key = self._get_cache_key(role, active_constraints)

            # Lookup base template from bounded LRU cache
            if cache_key in self._prompt_cache:
                base_template = self._prompt_cache[cache_key]
                self._prompt_cache.move_to_end(cache_key)
            else:
                base_template = self._synthesize_base_template(role, active_constraints)
                self._prompt_cache[cache_key] = base_template
                if len(self._prompt_cache) > self.max_cache_size:
                    self._prompt_cache.popitem(last=False)
                log_debug_telemetry("meta_prompt_synthesized", {"role": role, "length": len(base_template)})

            # Dynamically assemble the final prompt for this specific caller without polluting cache
            clean_snippets = [str(s).strip() for s in context_snippets[:3] if str(s).strip()]
            snippets_text = "\n".join([f"- {s}" for s in clean_snippets]) if clean_snippets else "None provided."

            system_prompt = (
                f"{base_template}\n"
                f"Core Task: {user_intent}\n"
                f"Request-Scoped Context Snippets:\n{snippets_text}"
            )
            return system_prompt


meta_prompt_engine = DynamicMetaPromptEngine()
