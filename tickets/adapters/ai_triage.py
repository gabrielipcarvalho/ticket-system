"""
AI Triage adapter — Protocol + NoOp stub + Mock + OpenAI real adapter.

Selected via settings.AI_TRIAGE_ENABLED (default False -> NoOp).
When enabled, requires AI_TRIAGE_API_KEY to use the OpenAI adapter.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Protocol, runtime_checkable

from django.conf import settings

from tickets.types.ai_triage_dto import (
    AiTriageInput,
    AiTriageResult,
    FollowUpQuestion,
    SuggestedClassification,
)

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────
# Protocol
# ─────────────────────────────────────────────────────────────────────


@runtime_checkable
class AiTriageAdapter(Protocol):
    """Interface for AI triage analysis."""

    def analyze(self, input: AiTriageInput) -> AiTriageResult | None:
        """Analyze a ticket and return triage suggestions, or None if unavailable."""
        ...


# ─────────────────────────────────────────────────────────────────────
# NoOp implementation (AI disabled — default)
# ─────────────────────────────────────────────────────────────────────


class NoOpTriageAdapter:
    """Returns None for every analysis request. AI is effectively disabled."""

    def analyze(self, input: AiTriageInput) -> AiTriageResult | None:
        logger.debug("NoOpTriageAdapter: AI triage disabled, returning None")
        return None


# ─────────────────────────────────────────────────────────────────────
# Mock implementation (deterministic fixture data for tests)
# ─────────────────────────────────────────────────────────────────────


class MockTriageAdapter:
    """Returns deterministic fixture data. Used in integration tests."""

    def analyze(self, input: AiTriageInput) -> AiTriageResult | None:
        return AiTriageResult(
            version="1.0",
            model="mock-model",
            analyzed_at=datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
            classification=SuggestedClassification(
                category="product_bug",
                subcategory="ui_frontend",
                urgency="medium",
                confidence=0.85,
            ),
            reasoning="Mock reasoning: ticket mentions UI issue.",
            follow_up_questions=[
                FollowUpQuestion(
                    gap="Browser not specified",
                    question="Which browser are you using?",
                ),
            ],
            triage_summary="Mock triage summary for testing.",
            metadata={"mock": True},
        )


# ─────────────────────────────────────────────────────────────────────
# OpenAI implementation (real LLM-backed triage)
# ─────────────────────────────────────────────────────────────────────


class OpenAiTriageAdapter:
    """Real OpenAI-backed triage adapter using GPT-4o-mini."""

    def __init__(self) -> None:
        import openai

        self._client = openai.OpenAI(api_key=settings.AI_TRIAGE_API_KEY)
        self._model = getattr(settings, "AI_TRIAGE_MODEL", "gpt-4o-mini-2024-07-18")
        self._timeout = getattr(settings, "AI_TRIAGE_TIMEOUT_SECONDS", 5)
        self._max_chars = getattr(settings, "AI_TRIAGE_MAX_DESCRIPTION_CHARS", 4000)

    def analyze(self, input: AiTriageInput) -> AiTriageResult | None:
        import json
        import time
        from datetime import datetime, timezone as tz

        import openai as openai_module

        from tickets.services.ai_triage_prompts import (
            PROMPT_VERSION,
            adjust_confidence,
            build_system_prompt,
            build_user_message,
        )

        ai_logger = logging.getLogger("tickets.ai_triage")

        try:
            system_prompt = build_system_prompt()
            user_message = build_user_message(
                input,
                client_profile=input.organization_context or None,
                max_description_chars=self._max_chars,
            )

            start = time.monotonic()
            response = self._client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_message},
                ],
                response_format={"type": "json_object"},
                timeout=self._timeout,
            )
            latency_ms = int((time.monotonic() - start) * 1000)

            raw = response.choices[0].message.content
            usage = response.usage
            data = json.loads(raw)

            # Validate classification against constants
            from tickets.constants.categories import CATEGORY_TREE
            from tickets.constants.urgency import Urgency

            cls = data.get("classification", {})
            cat = cls.get("category", "")
            sub = cls.get("subcategory", "")
            urg = cls.get("urgency", "")

            if cat not in CATEGORY_TREE:
                ai_logger.warning("AI suggested invalid category: %s", cat)
                return None
            if sub not in CATEGORY_TREE[cat].get("subcategories", {}):
                ai_logger.warning(
                    "AI suggested invalid subcategory: %s/%s", cat, sub
                )
                return None
            # Normalize common AI urgency mistakes
            _URGENCY_NORMALIZE = {
                "medium-high": "high",
                "medium-low": "medium",
                "low-medium": "medium",
                "high-critical": "critical",
                "very high": "critical",
                "very low": "low",
                "moderate": "medium",
                "severe": "critical",
                "minor": "low",
                "major": "high",
            }
            urg = _URGENCY_NORMALIZE.get(urg.lower(), urg)

            try:
                Urgency(urg)
            except ValueError:
                ai_logger.warning("AI suggested invalid urgency: %s", urg)
                return None

            raw_confidence = float(cls.get("confidence", 0.5))
            adjusted = adjust_confidence(
                result_confidence=raw_confidence,
                urgency=urg,
                category=cat,
                subcategory=sub,
                description_length=len(input.description),
            )

            result = AiTriageResult(
                version=PROMPT_VERSION,
                model=self._model,
                analyzed_at=datetime.now(tz.utc),
                classification=SuggestedClassification(
                    category=cat,
                    subcategory=sub,
                    urgency=urg,
                    confidence=adjusted,
                ),
                reasoning=data.get("reasoning", ""),
                follow_up_questions=[
                    FollowUpQuestion(
                        gap=q.get("gap", ""),
                        question=q.get("question", ""),
                    )
                    for q in data.get("follow_up_questions", [])
                ],
                triage_summary=data.get("triage_summary", ""),
                metadata={
                    "latency_ms": latency_ms,
                    "tokens_in": usage.prompt_tokens if usage else 0,
                    "tokens_out": usage.completion_tokens if usage else 0,
                    "raw_confidence": raw_confidence,
                    "adjusted_confidence": adjusted,
                    "prompt_version": PROMPT_VERSION,
                },
            )

            ai_logger.info(
                "AI triage: ticket=%s latency=%dms tokens_in=%d tokens_out=%d "
                "confidence=%.2f cat=%s/%s urg=%s",
                input.ticket_id,
                latency_ms,
                usage.prompt_tokens if usage else 0,
                usage.completion_tokens if usage else 0,
                adjusted,
                cat,
                sub,
                urg,
            )
            return result

        except openai_module.APITimeoutError:
            ai_logger.warning(
                "AI triage timed out for ticket %s", input.ticket_id
            )
            return None
        except openai_module.RateLimitError:
            ai_logger.warning(
                "AI triage rate limited (429) for ticket %s", input.ticket_id
            )
            return None
        except openai_module.APIError as e:
            ai_logger.warning(
                "AI triage API error for ticket %s: %s", input.ticket_id, e
            )
            return None
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            ai_logger.warning(
                "AI triage parse error for ticket %s: %s", input.ticket_id, e
            )
            return None
        except Exception:
            ai_logger.error(
                "AI triage unexpected error for ticket %s",
                input.ticket_id,
                exc_info=True,
            )
            return None


# ─────────────────────────────────────────────────────────────────────
# Factory
# ─────────────────────────────────────────────────────────────────────


def get_triage_adapter() -> AiTriageAdapter:
    """Return the AI triage adapter based on settings.AI_TRIAGE_ENABLED."""
    enabled: bool = getattr(settings, "AI_TRIAGE_ENABLED", False)

    if not enabled:
        return NoOpTriageAdapter()

    api_key = getattr(settings, "AI_TRIAGE_API_KEY", "")
    if not api_key:
        logger.warning(
            "AI_TRIAGE_ENABLED is True but AI_TRIAGE_API_KEY is not set. "
            "Falling back to NoOp."
        )
        return NoOpTriageAdapter()

    return OpenAiTriageAdapter()
