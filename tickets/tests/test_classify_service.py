"""
Unit tests for the classify pure service.

No database. No Django ORM. Pure function tests.
"""

import pytest

from tickets.constants.urgency import ImpactScope, Urgency, urgency_rank
from tickets.services.classify import classify, compute_urgency, make_classify_event
from tickets.types.dto import ClassificationResult, ClassifyInput
from tickets.types.errors import InvalidCategoryError


class TestComputeUrgency:
    """Tests for the compute_urgency function."""

    def test_floor_urgency_with_no_bumps(self):
        result = compute_urgency(
            category="product_howto",
            subcategory="getting_started",
            impact_scope=ImpactScope.SINGLE_USER.value,
        )
        assert result == Urgency.LOW.value

    def test_high_floor_stays_high(self):
        result = compute_urgency(
            category="product_bug",
            subcategory="data_corruption",
            impact_scope=ImpactScope.SINGLE_USER.value,
        )
        assert result == Urgency.HIGH.value

    def test_org_wide_impact_bumps_urgency(self):
        result = compute_urgency(
            category="product_bug",
            subcategory="ui_frontend",
            impact_scope=ImpactScope.ORGANIZATION.value,
        )
        # Floor is MEDIUM, org bump +1 → HIGH (within ceiling HIGH)
        assert result == Urgency.HIGH.value

    def test_department_impact_bumps_urgency(self):
        result = compute_urgency(
            category="product_bug",
            subcategory="ui_frontend",
            impact_scope=ImpactScope.DEPARTMENT.value,
        )
        # Floor is MEDIUM, department bump +1 → HIGH
        assert result == Urgency.HIGH.value

    def test_single_user_no_bump(self):
        result = compute_urgency(
            category="product_bug",
            subcategory="ui_frontend",
            impact_scope=ImpactScope.SINGLE_USER.value,
        )
        assert result == Urgency.MEDIUM.value

    def test_risk_flags_increase_urgency(self):
        result = compute_urgency(
            category="product_bug",
            subcategory="ui_frontend",
            impact_scope=ImpactScope.SINGLE_USER.value,
            risk_flags={"data_loss_risk": True, "security_risk": True},
        )
        # Floor MEDIUM (rank 1) + 2 risk flags → rank 3 = CRITICAL
        assert result == Urgency.CRITICAL.value

    def test_single_risk_flag_bump(self):
        result = compute_urgency(
            category="product_bug",
            subcategory="ui_frontend",
            impact_scope=ImpactScope.SINGLE_USER.value,
            risk_flags={"revenue_impact": True},
        )
        # Floor MEDIUM (rank 1) + 1 risk flag → rank 2 = HIGH
        assert result == Urgency.HIGH.value

    def test_urgency_clamped_to_critical_max(self):
        result = compute_urgency(
            category="product_bug",
            subcategory="data_corruption",
            impact_scope=ImpactScope.ORGANIZATION.value,
            risk_flags={
                "data_loss_risk": True,
                "security_risk": True,
                "revenue_impact": True,
                "compliance_risk": True,
            },
        )
        # Even with massive bumps, cannot exceed CRITICAL
        assert result == Urgency.CRITICAL.value

    def test_invalid_category_raises(self):
        with pytest.raises(InvalidCategoryError):
            compute_urgency(
                category="nonexistent",
                subcategory="also_nonexistent",
            )

    def test_invalid_subcategory_raises(self):
        with pytest.raises(InvalidCategoryError):
            compute_urgency(
                category="product_bug",
                subcategory="totally_fake",
            )

    def test_security_data_breach_always_critical(self):
        result = compute_urgency(
            category="security",
            subcategory="data_breach",
            impact_scope=ImpactScope.SINGLE_USER.value,
        )
        # Floor and ceiling are both CRITICAL
        assert result == Urgency.CRITICAL.value


class TestClassifyService:
    """Tests for the classify service function."""

    def test_classify_returns_classification_result(self):
        inp = ClassifyInput(
            category="product_bug",
            subcategory="backend_api",
            impact_scope=ImpactScope.TEAM.value,
        )
        result = classify(inp)

        assert result.category == "product_bug"
        assert result.subcategory == "backend_api"
        assert result.urgency == Urgency.MEDIUM.value

    def test_classify_with_risk_flags(self):
        inp = ClassifyInput(
            category="network",
            subcategory="vpn_remote",
            impact_scope=ImpactScope.ORGANIZATION.value,
            risk_flags={"revenue_impact": True},
        )
        result = classify(inp)

        assert result.category == "network"
        # Floor MEDIUM + org bump +1 + revenue +1 = CRITICAL
        assert result.urgency == Urgency.CRITICAL.value

    def test_classify_invalid_category_raises(self):
        inp = ClassifyInput(
            category="fake_category",
            subcategory="fake_sub",
        )
        with pytest.raises(InvalidCategoryError):
            classify(inp)


class TestUrgencyMonotonicity:
    """Property-style tests: higher impact/risk should never reduce urgency."""

    def test_more_risk_never_lowers_urgency(self):
        base = compute_urgency(
            category="product_bug",
            subcategory="ui_frontend",
            impact_scope=ImpactScope.SINGLE_USER.value,
            risk_flags={},
        )
        with_risk = compute_urgency(
            category="product_bug",
            subcategory="ui_frontend",
            impact_scope=ImpactScope.SINGLE_USER.value,
            risk_flags={"data_loss_risk": True},
        )
        assert urgency_rank(Urgency(with_risk)) >= urgency_rank(Urgency(base))

    def test_wider_impact_never_lowers_urgency(self):
        single = compute_urgency(
            category="product_bug",
            subcategory="backend_api",
            impact_scope=ImpactScope.SINGLE_USER.value,
        )
        org_wide = compute_urgency(
            category="product_bug",
            subcategory="backend_api",
            impact_scope=ImpactScope.ORGANIZATION.value,
        )
        assert urgency_rank(Urgency(org_wide)) >= urgency_rank(Urgency(single))


class TestUrgencyClamping:
    """Tests that verify the impact-vs-risk clamping invariant.

    Invariant: impact alone cannot exceed the subcategory ceiling,
    but risk flags can push urgency above it (up to CRITICAL).
    """

    def test_impact_alone_cannot_exceed_ceiling(self):
        # product_howto/getting_started has ceiling LOW
        result = compute_urgency(
            category="product_howto",
            subcategory="getting_started",
            impact_scope=ImpactScope.ORGANIZATION.value,
        )
        assert result == Urgency.LOW.value

    def test_impact_alone_respects_ceiling_on_narrow_range(self):
        # product_howto/workflow has ceiling LOW
        result = compute_urgency(
            category="product_howto",
            subcategory="workflow",
            impact_scope=ImpactScope.ORGANIZATION.value,
        )
        assert result == Urgency.LOW.value

    def test_risk_flags_can_exceed_ceiling(self):
        # product_howto/getting_started has ceiling LOW, but risk flags push above
        result = compute_urgency(
            category="product_howto",
            subcategory="getting_started",
            impact_scope=ImpactScope.SINGLE_USER.value,
            risk_flags={"data_loss_risk": True},
        )
        assert result == Urgency.MEDIUM.value

    def test_impact_clamped_then_risk_adds(self):
        # product_howto/getting_started: floor=LOW(0), ceiling=LOW(0)
        # org bump +1 → clamped to 0 (LOW)
        # then data_loss_risk +1 → rank 1 = MEDIUM
        result = compute_urgency(
            category="product_howto",
            subcategory="getting_started",
            impact_scope=ImpactScope.ORGANIZATION.value,
            risk_flags={"data_loss_risk": True},
        )
        assert result == Urgency.MEDIUM.value

    def test_impact_at_ceiling_boundary_does_not_exceed(self):
        # product_bug/ui_frontend: floor=MEDIUM(1), ceiling=HIGH(2)
        # org bump +1 → rank 2 = HIGH (exactly at ceiling, not above)
        result = compute_urgency(
            category="product_bug",
            subcategory="ui_frontend",
            impact_scope=ImpactScope.ORGANIZATION.value,
        )
        assert result == Urgency.HIGH.value


class TestOtherSubcategory:
    """Tests for the 'other' subcategory present in every category."""

    def test_every_category_has_other_subcategory(self):
        from tickets.constants.categories import CATEGORY_TREE

        for cat_key, cat_data in CATEGORY_TREE.items():
            subs = cat_data["subcategories"]
            assert "other" in subs, f"Category '{cat_key}' is missing 'other' subcategory"

    def test_classify_other_subcategory_returns_medium(self):
        from tickets.constants.categories import CATEGORY_TREE

        for cat_key in CATEGORY_TREE:
            inp = ClassifyInput(category=cat_key, subcategory="other")
            result = classify(inp)
            assert result.urgency == Urgency.MEDIUM.value, (
                f"Category '{cat_key}' other subcategory should return medium urgency"
            )


class TestMakeClassifyEvent:
    """Tests for the make_classify_event helper."""

    def test_produces_correct_event_entry(self):
        result = ClassificationResult(
            category="product_bug",
            subcategory="backend_api",
            urgency="high",
            impact_scope="team",
            risk_flags={},
        )
        event = make_classify_event(
            old_category="",
            old_urgency="medium",
            result=result,
        )

        assert event.action == "classified"
        assert event.old_value == "|medium"
        assert event.new_value == "product_bug|high"
        assert event.metadata == {"classification_method": "manual"}

    def test_ai_accepted_classification_method(self):
        result = ClassificationResult(
            category="network",
            subcategory="vpn_remote",
            urgency="critical",
            impact_scope="organization",
            risk_flags={"revenue_impact": True},
        )
        event = make_classify_event(
            old_category="",
            old_urgency="medium",
            result=result,
            classification_method="ai_accepted",
        )

        assert event.metadata == {"classification_method": "ai_accepted"}

    def test_ai_modified_classification_method(self):
        result = ClassificationResult(
            category="product_bug",
            subcategory="ui_frontend",
            urgency="medium",
            impact_scope="single_user",
            risk_flags={},
        )
        event = make_classify_event(
            old_category="product_howto",
            old_urgency="low",
            result=result,
            classification_method="ai_modified",
        )

        assert event.old_value == "product_howto|low"
        assert event.new_value == "product_bug|medium"
        assert event.metadata == {"classification_method": "ai_modified"}
