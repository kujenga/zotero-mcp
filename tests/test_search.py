"""Tests for search functionality"""

from typing import Any

from zotero_mcp import search_items


def test_search_items_basic(mock_zotero: Any, sample_item: dict[str, Any]) -> None:
    """Test basic search functionality"""
    mock_zotero.items.return_value = [sample_item]

    result = search_items("test")

    assert "Test Article" in result
    assert "**Key**: `ABCD1234`" in result
    assert "**Authors**: Doe, John; Smith, Jane" in result
    assert "This is a test abstract" in result

    # Verify search parameters
    mock_zotero.add_parameters.assert_called_once_with(
        q="test", qmode="titleCreatorYear", limit=10
    )


def test_search_items_includes_citation_key(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Search results carry the citation key so no follow-up lookup is needed"""
    sample_item["data"]["citationKey"] = "doe2024test"
    mock_zotero.items.return_value = [sample_item]

    result = search_items("test")

    assert "**Citation Key**: `doe2024test`" in result


def test_search_items_source_for_non_journal(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Search summaries report a source for item types beyond journal articles"""
    sample_item["data"]["itemType"] = "preprint"
    sample_item["data"]["repository"] = "arXiv"
    mock_zotero.items.return_value = [sample_item]

    result = search_items("test")

    assert "**Source**: arXiv" in result


def test_search_items_no_results(mock_zotero: Any) -> None:
    """Test search with no results"""
    mock_zotero.items.return_value = []

    result = search_items("nonexistent")

    assert "No items found" in result


def test_search_items_custom_params(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    """Test search with custom parameters"""
    mock_zotero.items.return_value = [sample_item]

    search_items("test", qmode="everything", limit=5)

    mock_zotero.add_parameters.assert_called_once_with(
        q="test", qmode="everything", limit=5
    )


def test_search_distinguishes_chapter_author_from_book_creators(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    sample_item["data"].update(
        itemType="bookSection",
        creators=[
            {"creatorType": "editor", "firstName": "Lee", "lastName": "Adams"},
            {"creatorType": "bookAuthor", "name": "Study Group"},
            {"creatorType": "author", "firstName": "Jo", "lastName": "Chen"},
        ],
    )
    mock_zotero.items.return_value = [sample_item]

    result = search_items("test")

    assert "**Authors**" not in result
    assert (
        "**Creators**: Chen, Jo (Author); Adams, Lee (Editor); Study Group (Book Author)"
        in result
    )


def test_search_prioritizes_authors_before_truncating_mixed_roles(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    sample_item["data"]["creators"] = [
        {"creatorType": "editor", "name": "Editorial Board"},
        {"creatorType": "translator", "name": "Translation Team"},
        {"creatorType": "author", "name": "First Lab"},
        {"creatorType": "author", "name": "Second Lab"},
    ]
    mock_zotero.items.return_value = [sample_item]

    result = search_items("test")

    assert (
        "**Creators**: First Lab (Author); Second Lab (Author); Editorial Board (Editor); et al."
        in result
    )
    assert "Translation Team" not in result


def test_search_does_not_credit_an_editor_only_book_to_an_author(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    sample_item["data"]["itemType"] = "book"
    sample_item["data"]["creators"] = [
        {"creatorType": "editor", "name": "Editorial Board"}
    ]
    mock_zotero.items.return_value = [sample_item]

    result = search_items("test")

    assert "**Creators**: Editorial Board (Editor)" in result
    assert "**Authors**" not in result


def test_search_preserves_compact_author_list(
    mock_zotero: Any, sample_item: dict[str, Any]
) -> None:
    sample_item["data"]["creators"] = [
        {"creatorType": "author", "name": name} for name in ("A", "B", "C", "D")
    ]
    mock_zotero.items.return_value = [sample_item]

    result = search_items("test")

    assert "**Authors**: A; B; C; et al." in result
