"""
Pure unit tests for the Markdown rendering + nh3 sanitization pipeline.

No Django imports. No database access.
"""

from tickets.services.comment_rendering import render_markdown


class TestRenderMarkdownEmpty:
    def test_empty_string_returns_empty(self):
        assert render_markdown("") == ""

    def test_none_like_empty(self):
        assert render_markdown("") == ""


class TestRenderMarkdownPlainText:
    def test_plain_text_wrapped_in_p(self):
        result = render_markdown("Hello world")
        assert "<p>" in result
        assert "Hello world" in result


class TestRenderMarkdownFormatting:
    def test_bold(self):
        result = render_markdown("**bold text**")
        assert "<strong>bold text</strong>" in result

    def test_italic(self):
        result = render_markdown("*italic text*")
        assert "<em>italic text</em>" in result

    def test_inline_code(self):
        result = render_markdown("`inline code`")
        assert "<code>inline code</code>" in result


class TestRenderMarkdownCodeBlocks:
    def test_fenced_code_block(self):
        md = "```\nprint('hello')\n```"
        result = render_markdown(md)
        assert "<pre>" in result
        assert "<code>" in result
        assert "print" in result


class TestRenderMarkdownTables:
    def test_table_rendering(self):
        md = "| A | B |\n|---|---|\n| 1 | 2 |"
        result = render_markdown(md)
        assert "<table>" in result
        assert "<th>" in result
        assert "<td>" in result


class TestRenderMarkdownStrikethrough:
    def test_strikethrough(self):
        result = render_markdown("~~deleted~~")
        assert "<s>deleted</s>" in result


class TestRenderMarkdownLineBreaks:
    def test_line_breaks_enabled(self):
        result = render_markdown("line1\nline2")
        assert "<br" in result


class TestRenderMarkdownTaskLists:
    def test_task_list_unchecked(self):
        result = render_markdown("- [ ] todo item")
        assert "todo item" in result
        assert "<input" in result

    def test_task_list_checked(self):
        result = render_markdown("- [x] done item")
        assert "done item" in result
        assert "checked" in result


class TestRenderMarkdownXSS:
    def test_script_tag_stripped(self):
        result = render_markdown("<script>alert(1)</script>")
        assert "<script>" not in result

    def test_onerror_stripped(self):
        """Img tag with onerror must not render as active HTML element."""
        result = render_markdown('<img src="x" onerror="alert(1)">')
        # With html=False, raw HTML is escaped to &lt;img...&gt;, making it inert.
        # Verify no active <img> tag exists in the output.
        assert "<img " not in result

    def test_javascript_url_stripped(self):
        """javascript: URLs must not appear in href attributes."""
        result = render_markdown('[click](javascript:alert(1))')
        # markdown-it-py with commonmark preset blocks javascript: URLs —
        # the link is not rendered as an <a> tag at all.
        assert 'href="javascript:' not in result


class TestRenderMarkdownURLSchemes:
    def test_http_url_allowed(self):
        result = render_markdown("[link](http://example.com)")
        assert 'href="http://example.com"' in result

    def test_https_url_allowed(self):
        result = render_markdown("[link](https://example.com)")
        assert 'href="https://example.com"' in result

    def test_mailto_url_allowed(self):
        result = render_markdown("[email](mailto:test@example.com)")
        assert 'href="mailto:test@example.com"' in result


class TestRenderMarkdownLinkAttributes:
    def test_noopener_noreferrer_on_links(self):
        result = render_markdown("[link](https://example.com)")
        assert "noopener" in result
        assert "noreferrer" in result


class TestRenderMarkdownHeadings:
    def test_h1(self):
        result = render_markdown("# Heading 1")
        assert "<h1>" in result

    def test_h2(self):
        result = render_markdown("## Heading 2")
        assert "<h2>" in result


class TestRenderMarkdownLists:
    def test_unordered_list(self):
        result = render_markdown("- item 1\n- item 2")
        assert "<ul>" in result
        assert "<li>" in result

    def test_ordered_list(self):
        result = render_markdown("1. first\n2. second")
        assert "<ol>" in result
        assert "<li>" in result


class TestRenderMarkdownBlockquote:
    def test_blockquote(self):
        result = render_markdown("> quoted text")
        assert "<blockquote>" in result
        assert "quoted text" in result


class TestRenderMarkdownHorizontalRule:
    def test_horizontal_rule(self):
        result = render_markdown("---")
        assert "<hr" in result


class TestRenderMarkdownMentions:
    def test_mention_rendered_as_span(self):
        body = "@[Alice Test](aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee) check this"
        result = render_markdown(body)
        assert '<span class="mention"' in result
        assert "@Alice Test</span>" in result

    def test_mention_span_has_data_attribute(self):
        body = "@[Bob Staff](11111111-2222-3333-4444-555555555555)"
        result = render_markdown(body)
        assert 'data-mention-id="11111111-2222-3333-4444-555555555555"' in result

    def test_mention_survives_nh3_sanitization(self):
        body = "@[Alice](aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee) with **bold**"
        result = render_markdown(body)
        assert '<span class="mention"' in result
        assert "<strong>bold</strong>" in result

    def test_multiple_mentions_rendered(self):
        body = (
            "@[Alice](aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee) and "
            "@[Bob](11111111-2222-3333-4444-555555555555)"
        )
        result = render_markdown(body)
        assert result.count('<span class="mention"') == 2

    def test_mention_without_match_passthrough(self):
        body = "@someone not a mention"
        result = render_markdown(body)
        assert '<span class="mention"' not in result
        assert "@someone" in result
