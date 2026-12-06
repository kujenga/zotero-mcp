import os
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel
from pyzotero import zotero

# Load environment variables
load_dotenv()


# Initialize Zotero client
def get_zotero_client() -> zotero.Zotero:
    """Get authenticated Zotero client using environment variables"""
    library_id = os.getenv("ZOTERO_LIBRARY_ID")
    library_type = os.getenv("ZOTERO_LIBRARY_TYPE", "user")
    api_key = os.getenv("ZOTERO_API_KEY") or None
    local = os.getenv("ZOTERO_LOCAL", "").lower() in ["true", "yes", "1"]
    if local:
        if not library_id:
            # Indicates "current user" for the local API
            library_id = "0"
    elif not all([library_id, api_key]):
        raise ValueError(
            "Missing required environment variables. Please set ZOTERO_LIBRARY_ID and ZOTERO_API_KEY"
        )

    return zotero.Zotero(
        library_id=library_id,
        library_type=library_type,
        api_key=api_key,
        local=local,
    )


class AttachmentDetails(BaseModel):
    key: str
    content_type: str


def _content_type_rank(content_type: str) -> int:
    normalized = content_type.split(";", 1)[0].strip().lower()
    if normalized == "application/pdf":
        return 0
    if normalized == "text/html":
        return 1
    if normalized:
        return 2
    return 3


# Follows Zotero desktop's Item.getBestAttachments() signals
# (https://github.com/zotero/zotero/blob/main/chrome/content/zotero/xpcom/data/item.js)
# adapted for full-text extraction: rank by content-type tier (PDF > HTML > other
# non-empty MIME > empty), then whether a non-empty attachment URL matches the
# parent item's URL, then earliest UTC ISO-8601 dateAdded timestamp, and finally
# API response order. All file-backed link modes (imported_file, imported_url
# from Zotero Connector, linked_file) share equal priority so a later manually
# attached supplement does not outrank a Connector PDF.
def _attachment_sort_key(
    child_data: dict[str, Any], index: int, parent_url: str
) -> tuple[int, int, int, str, int]:
    content_type = child_data.get("contentType") or ""
    child_url = child_data.get("url") or ""
    url_match_rank = 0 if (parent_url and child_url == parent_url) else 1
    date_added = child_data.get("dateAdded") or ""
    date_rank = 0 if date_added else 1
    return (
        _content_type_rank(content_type),
        url_match_rank,
        date_rank,
        date_added,
        index,
    )


def get_attachment_candidates(
    zot: zotero.Zotero,
    item: dict[str, Any],
) -> list[AttachmentDetails]:
    """Return the item's usable attachments, best first.

    A direct attachment yields itself; a regular item yields its child
    attachments ranked by _attachment_sort_key.
    """
    data = item.get("data") or {}
    item_type = data.get("itemType")
    item_key = data.get("key") or item.get("key") or ""

    # Direct attachment - skip bare URL bookmarks, trashed items, and missing keys
    if item_type == "attachment":
        if data.get("linkMode") == "linked_url" or data.get("deleted") or not item_key:
            return []
        return [
            AttachmentDetails(
                key=item_key,
                content_type=data.get("contentType") or "",
            )
        ]

    if not item_key:
        return []

    parent_url = data.get("url") or ""
    children: Any = zot.children(item_key)
    if not isinstance(children, list):
        raise TypeError(f"Unexpected children response type: {type(children).__name__}")

    ranked: list[tuple[tuple[int, int, int, str, int], AttachmentDetails]] = []
    for index, child in enumerate(children):
        if not isinstance(child, dict):
            continue
        child_data = child.get("data") or {}
        if child_data.get("itemType") != "attachment":
            continue
        if child_data.get("linkMode") == "linked_url" or child_data.get("deleted"):
            continue
        key = child_data.get("key") or child.get("key") or ""
        if not key:
            continue
        ranked.append(
            (
                _attachment_sort_key(child_data, index, parent_url),
                AttachmentDetails(
                    key=key,
                    content_type=child_data.get("contentType") or "",
                ),
            )
        )

    ranked.sort(key=lambda entry: entry[0])
    return [details for _, details in ranked]


def get_attachment_details(
    zot: zotero.Zotero,
    item: dict[str, Any],
) -> AttachmentDetails | None:
    """Get the best attachment's key and content type for a Zotero item."""
    candidates = get_attachment_candidates(zot, item)
    return candidates[0] if candidates else None
