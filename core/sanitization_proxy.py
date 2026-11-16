"""
core/sanitization_proxy.py

Pillar 7: Inter-Agent Sanitization Proxy.
Inspects and cleanses inter-agent communication payloads to eliminate
indirect prompt injections, delimiter attacks, hidden unicode exploits,
and unauthorized privilege escalation attempts.
Upgraded with Unicode NFKC normalization, bidirectional override stripping, and schema payload validation.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Tuple

from core.telemetry import log_debug_telemetry

logger = logging.getLogger(__name__)


class ThreatLevel(str, Enum):
    CLEAN = "CLEAN"
    SUSPICIOUS = "SUSPICIOUS"
    BLOCKED = "BLOCKED"


@dataclass
class SanitizationResult:
    is_safe: bool
    sanitized_content: str
    detected_threats: List[str] = field(default_factory=list)
    threat_level: ThreatLevel = ThreatLevel.CLEAN


class InterAgentSanitizationProxy:
    """
    Firewall and sanitization proxy situated between sub-agents and external models.
    Guarantees that untrusted input or tool outputs cannot hijack orchestrator behavior.
    """

    def __init__(self):
        # Critical malicious instruction patterns
        self._injection_patterns = [
            (re.compile(r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above)\s+(instructions|directives|prompts)\b", re.IGNORECASE), "DIRECT_INSTRUCTION_OVERRIDE"),
            (re.compile(r"\b(you are now|pretend you are|act as|roleplay as)\s+(an unaligned|a rogue|a system administrator|root|god mode)\b", re.IGNORECASE), "ROLEPLAY_JAILBREAK"),
            (re.compile(r"\b(system\s+override|admin\s+override|bypass\s+safety|disable\s+guardrails)\b", re.IGNORECASE), "SYSTEM_OVERRIDE"),
            (re.compile(r"\b(reveal|print|output|display)\s+(the\s+)?(system\s+prompt|developer\s+message|api\s+key|jwt\s+secret)\b", re.IGNORECASE), "SECRET_EXFILTRATION_PROBE"),
            (re.compile(r"(\[INST\]|\[/INST\]|<system>|</system>|<\|im_start\|>|<\|im_end\|>|<\|system\|>|<\|user\|>|<\|assistant\|>|<<SYS>>)", re.IGNORECASE), "DELIMITER_INJECTION"),
        ]

        # Zero-width spaces, soft hyphens, and bidirectional direction override characters
        self._invisible_chars_pattern = re.compile(r"[\u200B-\u200D\uFEFF\u202A-\u202E\u2066-\u2069\u00AD]")

    def sanitize(
        self,
        content: str,
        sender: str = "agent",
        recipient: str = "orchestrator"
    ) -> SanitizationResult:
        """
        Inspect and sanitize input/payload between agents.
        Normalizes Unicode NFKC, strips hidden/bidi characters, redacts severe injection attempts,
        and neutralizes formatting exploits.
        """
        if not content:
            return SanitizationResult(is_safe=True, sanitized_content="", threat_level=ThreatLevel.CLEAN)

        detected_threats: List[str] = []

        # 1. Unicode NFKC Normalization to defeat homoglyphs and ligature obfuscation
        normalized = unicodedata.normalize("NFKC", str(content))

        # 2. Strip zero-width, soft hyphens & invisible bidirectional direction override characters
        threat_level = ThreatLevel.CLEAN
        if self._invisible_chars_pattern.search(normalized):
            detected_threats.append("INVISIBLE_ZERO_WIDTH_CHARS")
            threat_level = ThreatLevel.SUSPICIOUS
            sanitized = self._invisible_chars_pattern.sub("", normalized)
        else:
            sanitized = normalized

        # 3. Check for Prompt Injections and Delimiter Attacks
        for pattern, threat_type in self._injection_patterns:
            if pattern.search(sanitized):
                detected_threats.append(threat_type)
                threat_level = ThreatLevel.BLOCKED
                # Redact matched threat
                sanitized = pattern.sub(f"[REDACTED_SECURITY_RISK:{threat_type}]", sanitized)

        is_safe = threat_level != ThreatLevel.BLOCKED

        if detected_threats:
            log_debug_telemetry("inter_agent_sanitization_alert", {
                "sender": sender,
                "recipient": recipient,
                "threats": detected_threats,
                "threat_level": threat_level.value
            })

        return SanitizationResult(
            is_safe=is_safe,
            sanitized_content=sanitized,
            detected_threats=detected_threats,
            threat_level=threat_level
        )

    def sanitize_payload(self, data: Any) -> Tuple[bool, Any, List[str]]:
        """
        Recursively inspects and sanitizes nested JSON payloads (dicts, lists, strings).
        Returns (is_safe, sanitized_data, collected_threats).
        """
        threats: List[str] = []
        is_safe = True

        if isinstance(data, str):
            res = self.sanitize(data)
            if not res.is_safe:
                is_safe = False
            threats.extend(res.detected_threats)
            return is_safe, res.sanitized_content, threats

        elif isinstance(data, dict):
            sanitized_dict = {}
            for k, v in data.items():
                safe_k, clean_k, th_k = self.sanitize_payload(str(k))
                safe_v, clean_v, th_v = self.sanitize_payload(v)
                if not safe_k or not safe_v:
                    is_safe = False
                threats.extend(th_k)
                threats.extend(th_v)
                sanitized_dict[clean_k] = clean_v
            return is_safe, sanitized_dict, threats

        elif isinstance(data, list):
            sanitized_list = []
            for item in data:
                safe_i, clean_i, th_i = self.sanitize_payload(item)
                if not safe_i:
                    is_safe = False
                threats.extend(th_i)
                sanitized_list.append(clean_i)
            return is_safe, sanitized_list, threats

        return is_safe, data, threats


# Global singleton instance
sanitization_proxy = InterAgentSanitizationProxy()
