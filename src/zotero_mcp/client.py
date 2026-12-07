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
# parent item's URL, then earliest UTC ISO-8601 dateAdded timestamp. The sort is
# stable, so remaining ties keep API response order. All file-backed link modes
# (imported_file, imported_url from Zotero Connector, linked_file) share equal
# priority so a later manually attached supplement does not outrank a Connector PDF.
def _attachment_sort_key(
    data: dict[str, Any], parent_url: str
) -> tuple[int, int, int, str]:
    date_added = data.get("dateAdded") or ""
    return (
        _content_type_rank(data.get("contentType") or ""),
        0 if parent_url and data.get("url") == parent_url else 1,
        0 if date_added else 1,
        date_added,
    )


# linked_url attachments are bare bookmarks with no stored file, so Zotero
# never indexes them; trashed attachments are skipped like Zotero does.
def _is_usable_attachment(data: dict[str, Any]) -> bool:
    return (
        data.get("itemType") == "attachment"
        and data.get("linkMode") != "linked_url"
        and not data.get("deleted")
    )


def _attachment_details(data: dict[str, Any]) -> AttachmentDetails:
    return AttachmentDetails(
        key=data["key"], content_type=data.get("contentType") or ""
    )


def get_attachment_candidates(
    zot: zotero.Zotero,
    item: dict[str, Any],
) -> list[AttachmentDetails]:
    """Return the item's usable attachments, best first.

    A direct attachment yields itself; a regular item yields its child
    attachments. Malformed API responses raise rather than read as "no
    attachments", so callers can report them as retryable lookup errors.
    """
    data = item["data"]
    if data["itemType"] == "attachment":
        return [_attachment_details(data)] if _is_usable_attachment(data) else []

    attachments = [
        child["data"]
        for child in zot.children(data["key"])
        if _is_usable_attachment(child["data"])
    ]
    parent_url = data.get("url") or ""
    attachments.sort(
        key=lambda child_data: _attachment_sort_key(child_data, parent_url)
    )
    return [_attachment_details(child_data) for child_data in attachments]
