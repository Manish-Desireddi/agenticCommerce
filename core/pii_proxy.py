"""
core/pii_proxy.py

Pillar 11: Bi-Directional PII Tokenization & Unmasking Proxy.
Detects and substitutes sensitive customer personal and financial data
with synthetic tokens before external LLM dispatch, restoring original values
upon receiving the model's completion.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from core.telemetry import log_debug_telemetry

logger = logging.getLogger(__name__)


@dataclass
class PIIMapping:
    token_to_value: Dict[str, str] = field(default_factory=dict)
    value_to_token: Dict[str, str] = field(default_factory=dict)


class BidirectionalPIIProxy:
    """
    Two-way proxy ensuring customer privacy across third-party LLM providers.
    Implements theoretical best-case O(L) single-pass tokenization and unmasking.
    """

    def __init__(self):
        # Single compiled alternation regex with named groups for O(L) single-pass tokenization
        self._combined_pattern = re.compile(
            r"(?P<EMAIL>\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,7}\b)"
            r"|(?P<PHONE>(?:\+91[\-\s]?)?[6789]\d{9}\b)"
            r"|(?P<CARD>\b(?:\d{4}[ -]?){3}\d{4}\b)"
            r"|(?P<PAN>\b[A-Z]{5}[0-9]{4}[A-Z]\b)"
            r"|(?P<AADHAAR>\b\d{4}\s\d{4}\s\d{4}\b)"
        )
        # Single compiled regex for O(L) single-pass dictionary unmasking
        self._token_pattern = re.compile(r"\[(?:EMAIL|PHONE|CARD|PAN|AADHAAR)_[0-9]+\]")

    def tokenize(self, text: str) -> Tuple[str, PIIMapping]:
        """
        Scan text, replace sensitive entities with synthetic tokens in a single O(L) pass,
        and return the sanitized text along with the bidirectional mapping.
        """
        if not text:
            return text, PIIMapping()

        mapping = PIIMapping()
        counters: Dict[str, int] = {}

        def _replacer(m: re.Match) -> str:
            entity_type = m.lastgroup or "PII"
            val = m.group(0)
            if val in mapping.value_to_token:
                return mapping.value_to_token[val]
            count = counters.get(entity_type, 0) + 1
            counters[entity_type] = count
            token = f"[{entity_type}_{count}]"
            mapping.token_to_value[token] = val
            mapping.value_to_token[val] = token
            return token

        sanitized = self._combined_pattern.sub(_replacer, text)

        if mapping.token_to_value:
            log_debug_telemetry("pii_tokenized", {
                "entity_count": len(mapping.token_to_value),
                "entities": list(counters.keys())
            })

        return sanitized, mapping

    def unmask(self, text: str, mapping: PIIMapping) -> str:
        """
        Restore original sensitive values from synthetic tokens in a single O(L) pass.
        """
        if not text or not mapping or not mapping.token_to_value:
            return text

        def _unmask_replacer(m: re.Match) -> str:
            tok = m.group(0)
            return mapping.token_to_value.get(tok, tok)

        return self._token_pattern.sub(_unmask_replacer, text)

    detokenize = unmask


# Global singleton instance
pii_proxy = BidirectionalPIIProxy()
