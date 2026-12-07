"""
Pure unit tests for the AI triage prompt builder.

No DB, no Django — tests only pure functions from ai_triage_prompts.py.
"""

import uuid

from tickets.constants.categories import CATEGORY_TREE
from tickets.constants.pathways import Pathway
from tickets.constants.urgency import Urgency
import pytest

from tickets.services.ai_triage_prompts import (
    PROMPT_VERSION,
    adjust_confidence,
    build_system_prompt,
    build_user_message,
)
from tickets.types.ai_triage_dto import AiTriageInput


class TestBuildSystemPrompt:

    def test_contains_all_categories(self):
        prompt = build_system_prompt()
        for cat_key in CATEGORY_TREE:
            assert cat_key in prompt

    def test_contains_all_subcategories(self):
        prompt = build_system_prompt()
        for cat_data in CATEGORY_TREE.values():
            for sub_key in cat_data["subcategories"]:
                assert sub_key in prompt

    def test_contains_urgency_levels(self):
        prompt = build_system_prompt()
        for u in Urgency:
            assert u.value in prompt

    def test_contains_pathways(self):
        prompt = build_system_prompt()
        for p in Pathway:
            assert p.value in prompt

    def test_contains_output_schema(self):
        prompt = build_system_prompt()
        assert '"classification"' in prompt
        assert '"category"' in prompt
        assert '"subcategory"' in prompt
        assert '"urgency"' in prompt
        assert '"confidence"' in prompt
        assert '"reasoning"' in prompt
        assert '"follow_up_questions"' in prompt
        assert '"triage_summary"' in prompt

    def test_contains_category_labels(self):
        prompt = build_system_prompt()
        for cat_data in CATEGORY_TREE.values():
            assert cat_data["label"] in prompt

    def test_contains_track_info(self):
        prompt = build_system_prompt()
        assert "product" in prompt
        assert "general_it" in prompt


class TestBuildUserMessage:

    def _make_input(self, **kwargs):
        defaults = {
            "ticket_id": uuid.uuid4(),
            "title": "Test title",
            "description": "Test description for the AI triage analysis.",
            "pathway": "issue",
        }
        defaults.update(kwargs)
        return AiTriageInput(**defaults)

    def test_includes_ticket_data(self):
        inp = self._make_input(title="VPN broken", description="Cannot connect to VPN since yesterday morning.")
        msg = build_user_message(inp)
        assert "VPN broken" in msg
        assert "Cannot connect to VPN" in msg
        assert "issue" in msg

    def test_truncates_long_description(self):
        long_desc = "x" * 5000
        inp = self._make_input(description=long_desc)
        msg = build_user_message(inp, max_description_chars=100)
        # The description in the message should be truncated
        assert len(msg) < 5000

    def test_includes_client_profile(self):
        inp = self._make_input()
        msg = build_user_message(inp, client_profile="Premium client, 50 users")
        assert "Premium client, 50 users" in msg
        assert "CLIENT CONTEXT" in msg

    def test_omits_client_profile_when_none(self):
        inp = self._make_input()
        msg = build_user_message(inp, client_profile=None)
        assert "CLIENT CONTEXT" not in msg

    def test_omits_client_profile_when_empty(self):
        inp = self._make_input()
        msg = build_user_message(inp, client_profile="")
        assert "CLIENT CONTEXT" not in msg


class TestAdjustConfidence:

    def test_boost_within_range(self):
        # ui_frontend: urgency range is medium-high
        result = adjust_confidence(
            result_confidence=0.7,
            urgency="medium",
            category="product_bug",
            subcategory="ui_frontend",
            description_length=200,
        )
        assert result == pytest.approx(0.8)  # 0.7 + 0.1 boost

    def test_no_boost_outside_range(self):
        # ui_frontend: urgency range is medium-high, low is outside
        result = adjust_confidence(
            result_confidence=0.7,
            urgency="low",
            category="product_bug",
            subcategory="ui_frontend",
            description_length=200,
        )
        assert result == 0.7  # no boost

    def test_cap_short_description(self):
        result = adjust_confidence(
            result_confidence=0.9,
            urgency="medium",
            category="product_bug",
            subcategory="ui_frontend",
            description_length=30,
        )
        assert result == 0.5  # capped at 0.5 for short descriptions

    def test_clamp_above_one(self):
        result = adjust_confidence(
            result_confidence=0.98,
            urgency="medium",
            category="product_bug",
            subcategory="ui_frontend",
            description_length=200,
        )
        assert result == 1.0  # 0.98 + 0.1 = 1.08, clamped to 1.0

    def test_clamp_below_zero(self):
        result = adjust_confidence(
            result_confidence=-0.5,
            urgency="low",
            category="product_bug",
            subcategory="ui_frontend",
            description_length=200,
        )
        assert result == 0.0

    def test_invalid_category_no_boost(self):
        result = adjust_confidence(
            result_confidence=0.6,
            urgency="medium",
            category="nonexistent",
            subcategory="fake",
            description_length=200,
        )
        assert result == 0.6

    def test_invalid_urgency_no_boost(self):
        result = adjust_confidence(
            result_confidence=0.6,
            urgency="mega_critical",
            category="product_bug",
            subcategory="ui_frontend",
            description_length=200,
        )
        assert result == 0.6


class TestPromptVersion:

    def test_version_is_nonempty_string(self):
        assert isinstance(PROMPT_VERSION, str)
        assert len(PROMPT_VERSION) > 0
