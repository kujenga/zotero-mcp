"""Tests for deterministic attachment selection and full-text error handling."""

from typing import Any

import pytest
from pyzotero.zotero_errors import HTTPError, ResourceNotFoundError

from zotero_mcp import MAX_FULLTEXT_ATTEMPTS, get_item_fulltext
from zotero_mcp.client import (
    AttachmentDetails,
    get_attachment_candidates,
    get_attachment_details,
)


def _child_attachment(
    key: str,
    content_type: str | None = "application/pdf",
    *,
    md5: str = "",
    link_mode: str | None = None,
    date_added: str | None = None,
    url: str | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "key": key,
        "itemType": "attachment",
        "md5": md5,
    }
    if content_type is not None:
        data["contentType"] = content_type
    if link_mode is not None:
        data["linkMode"] = link_mode
    if date_added is not None:
        data["dateAdded"] = date_added
    if url is not None:
        data["url"] = url
    return {"key": key, "data": data}


def test_get_item_fulltext_reports_lookup_error_with_metadata(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """A failed zot.children() call keeps metadata and reports a retryable error."""
    mock_zotero.item.return_value = sample_item
    mock_zotero.children.side_effect = RuntimeError("connection timed out")

    result = get_item_fulltext("ABCD1234")

    assert "Test Article" in result
    assert "10.1234/test" in result
    assert "Couldn't list attachments: connection timed out." in result
    assert "Metadata above is complete; retry for full text" in result
    assert "No suitable attachment found" not in result


def test_get_item_fulltext_sanitizes_multiline_pyzotero_http_error(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Multi-line pyzotero HTTPError messages keep only the first non-empty line."""
    mock_zotero.item.return_value = sample_item
    mock_zotero.children.side_effect = HTTPError(
        "\nCode: 503\nURL: https://api.zotero.org/users/123456/items/ABCD1234/children"
        "\nMethod: GET\nResponse: <html><body>Service Unavailable</body></html>"
    )

    result = get_item_fulltext("ABCD1234")

    assert "Test Article" in result
    assert "Couldn't list attachments: Code: 503." in result
    assert "<html>" not in result
    assert "https://api.zotero.org/users/123456" not in result


def test_get_item_fulltext_records_exception_type_when_message_empty(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Lookup errors with empty str() still record the exception class name."""

    class SilentTimeoutError(Exception):
        pass

    mock_zotero.item.return_value = sample_item
    mock_zotero.children.side_effect = SilentTimeoutError()

    result = get_item_fulltext("ABCD1234")

    assert "Couldn't list attachments: SilentTimeoutError." in result


def test_get_attachment_details_propagates_children_error(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """get_attachment_details lets transport errors propagate to the caller."""
    mock_zotero.children.side_effect = RuntimeError("connection reset")

    with pytest.raises(RuntimeError, match="connection reset"):
        get_attachment_details(mock_zotero, sample_item)


def test_get_attachment_details_does_not_pick_supplement_by_md5(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Attachment selection must not rank files by their MD5 hash."""
    main_pdf = _child_attachment("MAINPDF1", md5="0a1b2c3d4e")
    supplement_pdf = _child_attachment("SUPPLEM2", md5="f0e1d2c3b4")
    mock_zotero.children.return_value = [main_pdf, supplement_pdf]

    details = get_attachment_details(mock_zotero, sample_item)

    assert details == AttachmentDetails(key="MAINPDF1", content_type="application/pdf")


def test_get_attachment_details_prefers_earliest_date_across_file_link_modes(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Earlier Connector (imported_url) or linked_file PDFs beat later supplements."""
    later_supplement = _child_attachment(
        "SUPP1",
        md5="ffff",
        link_mode="imported_file",
        date_added="2024-06-01T00:00:00Z",
    )
    earlier_connector_pdf = _child_attachment(
        "MAIN2",
        md5="0001",
        link_mode="imported_url",
        date_added="2024-01-15T00:00:00Z",
    )
    mock_zotero.children.return_value = [later_supplement, earlier_connector_pdf]

    details = get_attachment_details(mock_zotero, sample_item)

    assert details == AttachmentDetails(key="MAIN2", content_type="application/pdf")


def test_get_attachment_details_prefers_parent_url_match_before_date(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """An attachment matching the parent item's URL beats an older preprint PDF."""
    preprint = _child_attachment(
        "PREPRINT1",
        link_mode="imported_url",
        date_added="2023-01-01T00:00:00Z",
        url="https://arxiv.org/pdf/2301.00001",
    )
    published = _child_attachment(
        "PUBLISHED2",
        link_mode="imported_url",
        date_added="2024-02-01T00:00:00Z",
        url=sample_item["data"]["url"],
    )
    mock_zotero.children.return_value = [preprint, published]

    details = get_attachment_details(mock_zotero, sample_item)

    assert details == AttachmentDetails(
        key="PUBLISHED2", content_type="application/pdf"
    )


def test_get_attachment_details_skips_linked_url_bookmarks(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """linked_url bookmarks have no stored file and are excluded from selection."""
    bookmark = _child_attachment(
        "BOOKMARK1",
        content_type="application/pdf",
        link_mode="linked_url",
        date_added="2020-01-01T00:00:00Z",
    )
    epub = _child_attachment(
        "EPUB2",
        content_type="application/epub+zip",
        link_mode="imported_file",
        date_added="2024-01-01T00:00:00Z",
    )
    mock_zotero.children.return_value = [bookmark, epub]

    details = get_attachment_details(mock_zotero, sample_item)

    assert details == AttachmentDetails(
        key="EPUB2", content_type="application/epub+zip"
    )

    # When an item only has a linked_url child, no attachment is returned.
    mock_zotero.children.return_value = [bookmark]
    assert get_attachment_details(mock_zotero, sample_item) is None


def test_get_attachment_details_content_type_ranking_tiers(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Content type priority ranks PDF > HTML > other non-empty > empty."""
    empty_ct = _child_attachment(
        "EMPTY1",
        content_type=None,
        date_added="2020-01-01T00:00:00Z",
    )
    other_ct = _child_attachment(
        "EPUB2",
        content_type="application/epub+zip",
        date_added="2021-01-01T00:00:00Z",
    )
    html = _child_attachment(
        "HTML3",
        content_type="text/html; charset=utf-8",
        date_added="2022-01-01T00:00:00Z",
    )
    pdf = _child_attachment(
        "PDF4",
        content_type="application/pdf",
        date_added="2025-01-01T00:00:00Z",
    )

    mock_zotero.children.return_value = [empty_ct, other_ct, html, pdf]
    assert get_attachment_details(mock_zotero, sample_item) == AttachmentDetails(
        key="PDF4", content_type="application/pdf"
    )

    mock_zotero.children.return_value = [empty_ct, other_ct, html]
    assert get_attachment_details(mock_zotero, sample_item) == AttachmentDetails(
        key="HTML3", content_type="text/html; charset=utf-8"
    )

    mock_zotero.children.return_value = [empty_ct, other_ct]
    assert get_attachment_details(mock_zotero, sample_item) == AttachmentDetails(
        key="EPUB2", content_type="application/epub+zip"
    )


def test_get_attachment_details_handles_direct_attachments_and_missing_keys(
    mock_zotero: Any,
) -> None:
    """Direct attachments validate keys/linkMode and tolerate missing contentType."""
    direct_no_ct = {
        "key": "DIRECT1",
        "data": {"itemType": "attachment", "contentType": None},
    }
    assert get_attachment_details(mock_zotero, direct_no_ct) == AttachmentDetails(
        key="DIRECT1", content_type=""
    )
    mock_zotero.children.assert_not_called()

    direct_bookmark = {
        "key": "DIRECT2",
        "data": {"itemType": "attachment", "linkMode": "linked_url"},
    }
    assert get_attachment_details(mock_zotero, direct_bookmark) is None

    direct_keyless = {"key": "", "data": {"itemType": "attachment"}}
    assert get_attachment_details(mock_zotero, direct_keyless) is None

    parent_keyless = {"key": "", "data": {"itemType": "journalArticle"}}
    assert get_attachment_details(mock_zotero, parent_keyless) is None
    mock_zotero.children.assert_not_called()


def test_get_attachment_details_tolerates_missing_content_type_and_skips_keyless(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Attachments missing contentType normalize to empty string; missing keys skip."""
    keyless = {"key": "", "data": {"itemType": "attachment"}}
    no_ct = _child_attachment("OTHER1", content_type=None)
    mock_zotero.children.return_value = [keyless, no_ct]

    details = get_attachment_details(mock_zotero, sample_item)

    assert details == AttachmentDetails(key="OTHER1", content_type="")


def test_get_item_fulltext_handles_fulltext_404_and_transient_errors(
    mock_zotero: Any, sample_item: dict[str, Any], sample_attachment: dict[str, Any]
) -> None:
    """fulltext_item 404s and transport errors preserve metadata and attachment info."""
    mock_zotero.item.return_value = sample_item
    mock_zotero.children.return_value = [sample_attachment]
    mock_zotero.fulltext_item.side_effect = ResourceNotFoundError(
        "\nCode: 404\nURL: https://api.zotero.org/users/123/items/XYZ789/fulltext"
        "\nMethod: GET\nResponse: Not found"
    )

    not_indexed = get_item_fulltext("ABCD1234")
    assert "Test Article" in not_indexed
    assert "`XYZ789`" in not_indexed
    assert "no full-text index was found in Zotero" in not_indexed

    mock_zotero.fulltext_item.side_effect = HTTPError(
        "\nCode: 503\nURL: https://api.zotero.org/users/123/items/XYZ789/fulltext"
        "\nMethod: GET\nResponse: <html>Service Unavailable</html>"
    )

    transient = get_item_fulltext("ABCD1234")
    assert "Test Article" in transient
    assert "`XYZ789`" in transient
    assert "Couldn't retrieve full text: Code: 503." in transient
    assert (
        "Metadata and attachment details above are complete; retry for full text"
        in transient
    )


def test_summarize_error_truncation_and_punctuation(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Long error messages preserve the ellipsis without trailing double dots."""
    mock_zotero.item.return_value = sample_item
    long_msg = "x" * 250
    mock_zotero.children.side_effect = RuntimeError(long_msg)

    result = get_item_fulltext("ABCD1234")
    expected_prefix = "x" * 197 + "..."
    assert f"Couldn't list attachments: {expected_prefix} Metadata above" in result
    assert "...." not in result

    # Dot-only message falls back to exception class name
    mock_zotero.children.side_effect = RuntimeError("...")
    dot_result = get_item_fulltext("ABCD1234")
    assert "Couldn't list attachments: RuntimeError." in dot_result


def test_get_attachment_details_rejects_non_list_children_and_skips_trashed_or_notes(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Non-list children raise TypeError; trashed attachments and notes are skipped."""
    mock_zotero.children.return_value = {"error": "rate limited"}
    with pytest.raises(TypeError, match="Unexpected children response type"):
        get_attachment_details(mock_zotero, sample_item)

    trashed_pdf = _child_attachment("TRASH1", date_added="2020-01-01T00:00:00Z")
    trashed_pdf["data"]["deleted"] = 1
    note_child = {"key": "NOTE1", "data": {"key": "NOTE1", "itemType": "note"}}
    undated_pdf = _child_attachment("UNDATED2", date_added=None)
    dated_pdf = _child_attachment("DATED3", date_added="2025-01-01T00:00:00Z")

    mock_zotero.children.return_value = [
        trashed_pdf,
        note_child,
        undated_pdf,
        dated_pdf,
    ]
    assert get_attachment_details(mock_zotero, sample_item) == AttachmentDetails(
        key="DATED3", content_type="application/pdf"
    )


def test_get_item_fulltext_handles_empty_content_and_unknown_type(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Whitespace-only fulltext content omits word count; empty MIME renders unknown."""
    mock_zotero.item.return_value = sample_item
    mock_zotero.children.return_value = [_child_attachment("ATT1", content_type=None)]
    mock_zotero.fulltext_item.return_value = {"content": "   \n\t  "}

    result = get_item_fulltext("ABCD1234")

    assert "- **Type**: unknown" in result
    assert "Word Count" not in result
    assert "Attachment is available but text extraction is not possible" in result


def _fulltext_by_key(responses: dict[str, Any]) -> Any:
    """Build a fulltext_item side effect that returns or raises per attachment key."""

    def fulltext_item(key: str) -> Any:
        response = responses[key]
        if isinstance(response, Exception):
            raise response
        return response

    return fulltext_item


def test_get_attachment_candidates_returns_all_usable_attachments_best_first(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    mock_zotero.children.return_value = [
        _child_attachment("SNAPSHOT", "text/html", date_added="2024-01-01T00:00:00Z"),
        _child_attachment(
            "LATERPDF", link_mode="imported_file", date_added="2024-01-03T00:00:00Z"
        ),
        _child_attachment("BOOKMARK", "text/html", link_mode="linked_url"),
        _child_attachment(
            "EARLYPDF", link_mode="imported_url", date_added="2024-01-02T00:00:00Z"
        ),
    ]

    keys = [c.key for c in get_attachment_candidates(mock_zotero, sample_item)]

    assert keys == ["EARLYPDF", "LATERPDF", "SNAPSHOT"]


def test_get_item_fulltext_falls_back_when_best_attachment_has_no_text(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """A scanned Connector PDF with an empty index doesn't hide an OCR'd copy."""
    mock_zotero.item.return_value = sample_item
    mock_zotero.children.return_value = [
        _child_attachment(
            "OCRCOPY1", link_mode="imported_file", date_added="2024-11-23T22:18:21Z"
        ),
        _child_attachment(
            "SCANNED1", link_mode="imported_url", date_added="2024-11-23T22:14:40Z"
        ),
    ]
    mock_zotero.fulltext_item.side_effect = _fulltext_by_key(
        {
            "SCANNED1": {"content": "", "indexedPages": 100, "totalPages": 100},
            "OCRCOPY1": {"content": "recognized text of the report"},
        }
    )

    result = get_item_fulltext("ABCD1234")

    assert "Test Article" in result
    assert "- **Key**: `OCRCOPY1`" in result
    assert "**Other attachments checked**: `SCANNED1` (no extractable text)" in result
    assert "- **Word Count**: ~5" in result
    assert "recognized text of the report" in result
    assert "text extraction is not possible" not in result


def test_get_item_fulltext_reports_best_attachment_when_none_has_text(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    mock_zotero.item.return_value = sample_item
    mock_zotero.children.return_value = [
        _child_attachment("FIRSTPDF", date_added="2024-01-01T00:00:00Z"),
        _child_attachment("SNAPSHOT", "text/html", date_added="2024-01-02T00:00:00Z"),
    ]
    mock_zotero.fulltext_item.side_effect = _fulltext_by_key(
        {
            "FIRSTPDF": {"content": "   "},
            "SNAPSHOT": ResourceNotFoundError("\nCode: 404\nResponse: Not found"),
        }
    )

    result = get_item_fulltext("ABCD1234")

    assert "- **Key**: `FIRSTPDF`" in result
    assert "**Other attachments checked**: `SNAPSHOT` (no full-text index)" in result
    assert "text extraction is not possible" in result
    assert "Word Count" not in result


def test_get_item_fulltext_prefers_retry_cue_when_a_fallback_errors(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """A transient error on any candidate means a retry may still find text."""
    mock_zotero.item.return_value = sample_item
    mock_zotero.children.return_value = [
        _child_attachment("FIRSTPDF", date_added="2024-01-01T00:00:00Z"),
        _child_attachment("OTHERPDF", date_added="2024-01-02T00:00:00Z"),
    ]
    mock_zotero.fulltext_item.side_effect = _fulltext_by_key(
        {
            "FIRSTPDF": {"content": ""},
            "OTHERPDF": HTTPError("\nCode: 503\nResponse: <html>Unavailable</html>"),
        }
    )

    result = get_item_fulltext("ABCD1234")

    assert "- **Key**: `FIRSTPDF`" in result
    assert "`OTHERPDF` (error retrieving full text)" in result
    assert "Couldn't retrieve full text: Code: 503." in result
    assert "retry for full text" in result


def test_get_item_fulltext_caps_fallback_attempts(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    mock_zotero.item.return_value = sample_item
    mock_zotero.children.return_value = [
        _child_attachment(f"PDF{i:05d}", date_added=f"2024-01-0{i + 1}T00:00:00Z")
        for i in range(MAX_FULLTEXT_ATTEMPTS + 2)
    ]
    mock_zotero.fulltext_item.return_value = {"content": ""}

    result = get_item_fulltext("ABCD1234")

    assert mock_zotero.fulltext_item.call_count == MAX_FULLTEXT_ATTEMPTS
    assert "- **Key**: `PDF00000`" in result
    assert f"`PDF{MAX_FULLTEXT_ATTEMPTS:05d}`" not in result
