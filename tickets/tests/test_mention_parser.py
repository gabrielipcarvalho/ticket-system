"""
Pure unit tests for the mention parser.

No Django imports. No database access.
"""

from uuid import UUID

from tickets.services.mention_parser import extract_mention_ids


class TestExtractMentionIdsSingle:
    def test_single_mention(self):
        body = "Hey @[Alice Test](aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee) check this"
        result = extract_mention_ids(body)
        assert result == [UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")]

    def test_mention_at_start(self):
        body = "@[Bob Staff](11111111-2222-3333-4444-555555555555) please review"
        result = extract_mention_ids(body)
        assert result == [UUID("11111111-2222-3333-4444-555555555555")]

    def test_mention_at_end(self):
        body = "Assigning to @[Carol Other](aaaaaaaa-1111-2222-3333-444444444444)"
        result = extract_mention_ids(body)
        assert result == [UUID("aaaaaaaa-1111-2222-3333-444444444444")]


class TestExtractMentionIdsMultiple:
    def test_multiple_distinct_mentions(self):
        body = (
            "@[Alice](aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee) and "
            "@[Bob](11111111-2222-3333-4444-555555555555) please see this"
        )
        result = extract_mention_ids(body)
        assert len(result) == 2
        assert UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee") in result
        assert UUID("11111111-2222-3333-4444-555555555555") in result


class TestExtractMentionIdsDeduplicated:
    def test_duplicate_mentions_deduplicated(self):
        uid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        body = f"@[Alice]({uid}) mentioned twice @[Alice Test]({uid})"
        result = extract_mention_ids(body)
        assert len(result) == 1
        assert result[0] == UUID(uid)

    def test_preserves_first_occurrence_order(self):
        uid_a = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        uid_b = "11111111-2222-3333-4444-555555555555"
        body = f"@[Alice]({uid_a}) then @[Bob]({uid_b}) then @[Alice]({uid_a})"
        result = extract_mention_ids(body)
        assert result == [UUID(uid_a), UUID(uid_b)]


class TestExtractMentionIdsEmpty:
    def test_empty_string(self):
        assert extract_mention_ids("") == []

    def test_no_mentions(self):
        assert extract_mention_ids("Hello world, no mentions here") == []

    def test_none_like_empty(self):
        assert extract_mention_ids("") == []


class TestExtractMentionIdsInvalid:
    def test_malformed_mention_ignored(self):
        body = "@[Name](not-a-uuid) some text"
        assert extract_mention_ids(body) == []

    def test_incomplete_mention_ignored(self):
        body = "@[Name] some text"
        assert extract_mention_ids(body) == []

    def test_at_symbol_alone_ignored(self):
        body = "@ someone @ else"
        assert extract_mention_ids(body) == []
