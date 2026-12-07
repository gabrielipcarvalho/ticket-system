from django.http import QueryDict
from django.test import RequestFactory

from datetime import timedelta
from uuid import uuid4

from tickets.templatetags.ticket_tags import (
    dict_lookup,
    duration_short,
    initials,
    pathway_label,
    query_string,
    sla_badge_class,
    sla_label,
    sort_indicator,
    sort_url,
    status_label,
    urgency_label,
)


class TestPathwayLabelFilter:
    def test_known_values(self):
        assert pathway_label("issue") == "Ticket"
        assert pathway_label("request") == "Services"
        assert pathway_label("question") == "Question"
        assert pathway_label("suggestion") == "Suggestion"

    def test_unknown_value_titlecased(self):
        assert pathway_label("some_unknown") == "Some Unknown"


class TestStatusLabelFilter:
    def test_known_value(self):
        assert status_label("in_progress") == "In Progress"
        assert status_label("new") == "New"

    def test_unknown_value(self):
        assert status_label("something_weird") == "Something Weird"


class TestUrgencyLabelFilter:
    def test_known_value(self):
        assert urgency_label("critical") == "Critical"
        assert urgency_label("low") == "Low"

    def test_unknown_value(self):
        assert urgency_label("extreme") == "Extreme"


def _make_context(query_string_str=""):
    """Build a minimal template context with a request containing GET params."""
    factory = RequestFactory()
    request = factory.get(f"/?{query_string_str}" if query_string_str else "/")
    return {"request": request}


class TestQueryStringTag:
    def test_adds_param(self):
        context = _make_context()
        result = query_string(context, page="2")
        assert result == "?page=2"

    def test_preserves_existing(self):
        context = _make_context("q=hello")
        result = query_string(context, page="3")
        assert "q=hello" in result
        assert "page=3" in result

    def test_overrides_existing(self):
        context = _make_context("page=1&q=test")
        result = query_string(context, page="5")
        assert "page=5" in result
        assert "page=1" not in result

    def test_removes_empty_value(self):
        context = _make_context("page=1&q=test")
        result = query_string(context, q="")
        assert "q=" not in result
        assert "page=1" in result

    def test_empty_result_when_all_removed(self):
        context = _make_context("q=test")
        result = query_string(context, q="")
        assert result == ""


class TestSortUrlTag:
    def test_toggles_to_ascending(self):
        context = _make_context("ordering=-created_at")
        result = sort_url(context, "created_at")
        assert "ordering=created_at" in result
        assert "page=1" in result

    def test_toggles_to_descending(self):
        context = _make_context("ordering=created_at")
        result = sort_url(context, "created_at")
        assert "ordering=-created_at" in result

    def test_different_field_sorts_ascending(self):
        context = _make_context("ordering=-created_at")
        result = sort_url(context, "status")
        assert "ordering=status" in result


class TestSortIndicatorTag:
    def test_ascending(self):
        assert sort_indicator("status", "status") == "asc"

    def test_descending(self):
        assert sort_indicator("-status", "status") == "desc"

    def test_no_match(self):
        assert sort_indicator("-created_at", "status") == ""

    def test_partial_match_not_confused(self):
        assert sort_indicator("status", "stat") == ""


class TestSlaBadgeClassFilter:
    def test_enum_values(self):
        from tickets.constants.sla import SlaStatus
        assert "emerald" in sla_badge_class(SlaStatus.ON_TRACK)
        assert "emerald" in sla_badge_class(SlaStatus.MET)
        assert "amber" in sla_badge_class(SlaStatus.AT_RISK)
        assert "red" in sla_badge_class(SlaStatus.BREACHED)
        assert "gray" in sla_badge_class(SlaStatus.NOT_APPLICABLE)

    def test_string_values(self):
        assert "emerald" in sla_badge_class("on_track")
        assert "red" in sla_badge_class("breached")

    def test_invalid_string_falls_back(self):
        assert "gray" in sla_badge_class("invalid_value")


class TestSlaLabelFilter:
    def test_enum_values(self):
        from tickets.constants.sla import SlaStatus
        assert sla_label(SlaStatus.ON_TRACK) == "On Track"
        assert sla_label(SlaStatus.MET) == "Met"
        assert sla_label(SlaStatus.AT_RISK) == "At Risk"
        assert sla_label(SlaStatus.BREACHED) == "Breached"
        assert sla_label(SlaStatus.NOT_APPLICABLE) == "N/A"

    def test_string_values(self):
        assert sla_label("on_track") == "On Track"
        assert sla_label("breached") == "Breached"

    def test_invalid_string(self):
        assert sla_label("nonsense") == "N/A"


class TestDictLookupFilter:
    def test_basic_lookup(self):
        d = {"foo": "bar"}
        assert dict_lookup(d, "foo") == "bar"

    def test_missing_key(self):
        d = {"foo": "bar"}
        assert dict_lookup(d, "baz") is None

    def test_uuid_key_fallback(self):
        uid = uuid4()
        d = {uid: "value_by_uuid"}
        assert dict_lookup(d, uid) == "value_by_uuid"

    def test_none_dict(self):
        assert dict_lookup(None, "key") is None

    def test_non_dict(self):
        assert dict_lookup("not a dict", "key") is None


class TestDurationShortFilter:
    def test_minutes_only(self):
        assert duration_short(timedelta(minutes=45)) == "45m"

    def test_hours_and_minutes(self):
        assert duration_short(timedelta(hours=2, minutes=30)) == "2h 30m"

    def test_hours_only(self):
        assert duration_short(timedelta(hours=4)) == "4h"

    def test_days_and_hours(self):
        assert duration_short(timedelta(days=3, hours=4)) == "3d 4h"

    def test_days_only(self):
        assert duration_short(timedelta(days=2)) == "2d"

    def test_zero(self):
        assert duration_short(timedelta(0)) == "0m"

    def test_negative(self):
        assert duration_short(timedelta(seconds=-100)) == "0m"

    def test_non_timedelta(self):
        assert duration_short("not a timedelta") == ""

    def test_none(self):
        assert duration_short(None) == ""


class TestInitialsFilter:
    def test_two_names(self):
        assert initials("John Doe") == "JD"

    def test_single_name(self):
        assert initials("Alice") == "AL"

    def test_empty_string(self):
        assert initials("") == "??"

    def test_single_char(self):
        assert initials("A") == "A"

    def test_three_parts_uses_first_and_last(self):
        assert initials("Mary Jane Watson") == "MW"
