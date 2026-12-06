"""Tests for item metadata and fulltext operations"""

from typing import Any

import pytest
from pyzotero.errors import HTTPError, ResourceNotFoundError

from zotero_mcp import get_item_fulltext, get_item_metadata


def test_get_item_metadata(mock_zotero: Any, sample_item: dict[str, Any]) -> None:
    """Test retrieving item metadata"""
    mock_zotero.item.return_value = sample_item

    result = get_item_metadata("ABCD1234")

    assert "## Test Article" in result
    assert "Item Key: `ABCD1234`" in result
    assert "Type: journalArticle" in result
    assert "Date: 2024" in result
    assert "Doe, John; Smith, Jane" in result
    assert "### Abstract" in result
    assert "This is a test abstract" in result
    assert "### Tags" in result
    assert "`test`" in result and "`article`" in result
    assert "URL: https://example.com" in result
    assert "DOI: 10.1234/test" in result
    assert "Number of notes/attachments: 2" in result


def test_get_item_metadata_not_found(mock_zotero: Any) -> None:
    """Test retrieving metadata for nonexistent item"""
    mock_zotero.item.return_value = None

    result = get_item_metadata("NONEXISTENT")

    assert "No item found" in result


def test_get_item_fulltext(
    mock_zotero: Any, sample_item: dict[str, Any], sample_attachment: dict[str, Any]
) -> None:
    """Test retrieving item fulltext"""
    mock_zotero.item.return_value = sample_item
    mock_zotero.children.return_value = [sample_attachment]
    mock_zotero.fulltext_item.return_value = {"content": "Sample full text content"}

    result = get_item_fulltext("ABCD1234")

    assert "Test Article" in result
    assert "Sample full text content" in result
    assert "XYZ789" in result  # Attachment key


def test_get_item_fulltext_no_attachment(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Test retrieving fulltext when no attachment is available"""
    mock_zotero.item.return_value = sample_item
    mock_zotero.children.return_value = []

    result = get_item_fulltext("ABCD1234")

    assert "No suitable attachment found" in result


@pytest.mark.parametrize(
    ("tool", "label"),
    [(get_item_metadata, "metadata"), (get_item_fulltext, "full text")],
)
def test_item_tools_summarize_pyzotero_errors(
    mock_zotero: Any, tool: Any, label: str
) -> None:
    """Unknown keys read as not found; other errors stay single-line without URLs."""
    mock_zotero.item.side_effect = ResourceNotFoundError(
        "\nCode: 404\nURL: http://localhost:23119/api/users/123/items/ZZZZZZZZ"
        "\nMethod: GET\nResponse: Not found"
    )
    assert tool("ZZZZZZZZ") == "No item found with key: ZZZZZZZZ"

    mock_zotero.item.side_effect = HTTPError(
        "\nCode: 503\nURL: https://api.zotero.org/users/123/items/ABCD1234"
        "\nMethod: GET\nResponse: <html>Service Unavailable</html>"
    )
    assert tool("ABCD1234") == f"Error retrieving item {label}: Code: 503"
