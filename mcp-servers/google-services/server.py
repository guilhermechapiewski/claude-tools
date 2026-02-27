#!/usr/bin/env python3
"""
Google Services MCP Server using FastMCP.

This server is spawned by Claude Code as a subprocess (stdio transport).
It authenticates with Google APIs via stored OAuth tokens and exposes
tools for Calendar (7), Gmail (5), Drive (1), Docs (3), and Sheets (5).

Never run this script directly - Claude Code manages its lifecycle.
To test manually: ~/.claude/google-services/.venv/bin/python ~/.claude/google-services/server.py
"""

import json
import os
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Path constants
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).parent.resolve()
TOKEN_PATH = BASE_DIR / "credentials" / "token.json"
CLIENT_SECRET_PATH = BASE_DIR / "credentials" / "client_secret.json"
SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/gmail.readonly",       # read + search
    "https://www.googleapis.com/auth/gmail.send",           # send only, no delete
    "https://www.googleapis.com/auth/documents",            # Docs read/write
    "https://www.googleapis.com/auth/spreadsheets",         # Sheets read/write
    "https://www.googleapis.com/auth/drive.file",  # search/list + rename files created by app
]


# ---------------------------------------------------------------------------
# Google API credential management
# ---------------------------------------------------------------------------

def _load_credentials():
    """
    Load and refresh Google OAuth credentials from token.json.

    Returns a valid google.oauth2.credentials.Credentials object.
    Raises RuntimeError with actionable message if setup has not been completed.
    """
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request

    if not TOKEN_PATH.exists():
        raise RuntimeError(
            f"Google Calendar is not authorized yet.\n"
            f"Run the setup script to authorize access:\n"
            f"  ~/.claude/google-services/.venv/bin/python "
            f"~/.claude/google-services/setup.py"
        )

    with open(TOKEN_PATH) as f:
        token_data = json.load(f)

    creds = Credentials(
        token=token_data.get("token"),
        refresh_token=token_data.get("refresh_token"),
        token_uri=token_data.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=token_data.get("client_id"),
        client_secret=token_data.get("client_secret"),
        scopes=token_data.get("scopes", SCOPES),
    )

    # Refresh the token if it has expired
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        # Persist the refreshed token securely
        updated = {
            "token": creds.token,
            "refresh_token": creds.refresh_token,
            "token_uri": creds.token_uri,
            "client_id": creds.client_id,
            "client_secret": creds.client_secret,
            "scopes": list(creds.scopes) if creds.scopes else SCOPES,
        }
        fd = os.open(str(TOKEN_PATH), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(updated, f, indent=2)
        os.chmod(TOKEN_PATH, stat.S_IRUSR | stat.S_IWUSR)

    return creds


def _get_calendar_service():
    """Build and return an authenticated Google Calendar API service object."""
    from googleapiclient.discovery import build

    creds = _load_credentials()
    return build("calendar", "v3", credentials=creds)


def _get_gmail_service():
    """Build and return an authenticated Gmail API service object."""
    from googleapiclient.discovery import build

    creds = _load_credentials()
    return build("gmail", "v1", credentials=creds)


def _get_docs_service():
    """Build and return an authenticated Google Docs API service object."""
    from googleapiclient.discovery import build

    creds = _load_credentials()
    return build("docs", "v1", credentials=creds)


def _get_sheets_service():
    """Build and return an authenticated Google Sheets API service object."""
    from googleapiclient.discovery import build

    creds = _load_credentials()
    return build("sheets", "v4", credentials=creds)


def _get_drive_service():
    """Build and return an authenticated Google Drive API service object."""
    from googleapiclient.discovery import build

    creds = _load_credentials()
    return build("drive", "v3", credentials=creds)


def _decode_email_body(payload: dict) -> str:
    """
    Recursively decode an email body from a Gmail API message payload.
    Prefers text/plain; falls back to text/html (tags stripped).
    """
    import base64
    import re

    mime_type = payload.get("mimeType", "")
    if mime_type == "text/plain":
        data = payload.get("body", {}).get("data", "")
        return (
            base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
            if data
            else ""
        )
    if mime_type == "text/html":
        data = payload.get("body", {}).get("data", "")
        html = (
            base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
            if data
            else ""
        )
        return re.sub(r"<[^>]+>", "", html).strip()
    # Recurse: prefer plain parts first, then html, then anything
    for part in payload.get("parts", []):
        if part.get("mimeType") == "text/plain":
            return _decode_email_body(part)
    for part in payload.get("parts", []):
        if part.get("mimeType") == "text/html":
            return _decode_email_body(part)
    for part in payload.get("parts", []):
        result = _decode_email_body(part)
        if result:
            return result
    return ""


def _simplify_email(msg: dict) -> dict:
    """Normalize a Gmail API message object to a clean, readable dict."""
    headers = {
        h["name"].lower(): h["value"]
        for h in msg.get("payload", {}).get("headers", [])
    }
    return {
        "id": msg.get("id"),
        "threadId": msg.get("threadId"),
        "from": headers.get("from", ""),
        "to": headers.get("to", ""),
        "cc": headers.get("cc", ""),
        "subject": headers.get("subject", "(No subject)"),
        "date": headers.get("date", ""),
        "snippet": msg.get("snippet", ""),
        "labelIds": msg.get("labelIds", []),
        "body": _decode_email_body(msg.get("payload", {})),
    }


def _extract_document_text(doc: dict, max_chars: int = 100_000) -> str:
    """
    Walk a Google Docs API document body to extract plain text.

    The structure is: body → content[] → paragraph → elements[] →
    textRun → content. Truncates at max_chars.
    """
    text_parts: list[str] = []
    total = 0
    for element in doc.get("body", {}).get("content", []):
        for para_element in element.get("paragraph", {}).get("elements", []):
            text_run = para_element.get("textRun")
            if text_run:
                content = text_run.get("content", "")
                if total + len(content) > max_chars:
                    text_parts.append(content[: max_chars - total])
                    return "".join(text_parts)
                text_parts.append(content)
                total += len(content)
    return "".join(text_parts)


def _simplify_drive_file(file: dict) -> dict:
    """Normalize a Drive file resource to a clean, readable dict."""
    return {
        "id": file.get("id"),
        "name": file.get("name"),
        "mimeType": file.get("mimeType"),
        "webViewLink": file.get("webViewLink"),
        "createdTime": file.get("createdTime"),
        "modifiedTime": file.get("modifiedTime"),
        "owners": [
            o.get("emailAddress", o.get("displayName", ""))
            for o in file.get("owners", [])
        ],
    }


# ---------------------------------------------------------------------------
# FastMCP server definition
# ---------------------------------------------------------------------------

from mcp.server.fastmcp import FastMCP

mcp = FastMCP(
    name="google-services",
    instructions=(
        "Google Calendar, Gmail, Google Docs, and Google Sheets integration. "
        "Use these tools to read and manage the user's Google Calendar events, "
        "Gmail, Google Docs, and Google Sheets. Always confirm destructive "
        "actions (delete/update on calendar) with the user before proceeding. "
        "When creating events, ask for any missing required information rather than "
        "making assumptions about dates and times. Never send or delete email without "
        "explicit user confirmation. For Docs and Sheets, confirm before creating new "
        "documents or overwriting existing data."
    ),
)


# ---------------------------------------------------------------------------
# Tool: list_calendars
# ---------------------------------------------------------------------------

@mcp.tool()
def list_calendars() -> str:
    """
    List all Google Calendars accessible to the authenticated user.

    Returns a JSON array of calendars with id, summary, description,
    timeZone, and accessRole fields.
    """
    service = _get_calendar_service()
    result = service.calendarList().list().execute()
    calendars = result.get("items", [])

    simplified = [
        {
            "id": cal.get("id"),
            "summary": cal.get("summary"),
            "description": cal.get("description", ""),
            "timeZone": cal.get("timeZone"),
            "accessRole": cal.get("accessRole"),
            "primary": cal.get("primary", False),
        }
        for cal in calendars
    ]
    return json.dumps(simplified, indent=2)


# ---------------------------------------------------------------------------
# Tool: list_events
# ---------------------------------------------------------------------------

@mcp.tool()
def list_events(
    calendar_id: str = "primary",
    time_min: Optional[str] = None,
    time_max: Optional[str] = None,
    max_results: int = 25,
    single_events: bool = True,
    order_by: str = "startTime",
) -> str:
    """
    List calendar events within an optional date range.

    Args:
        calendar_id: Calendar ID to query. Use 'primary' for the main calendar.
                     Get other IDs from list_calendars.
        time_min: Start of date range in RFC 3339 format, e.g. '2026-02-01T00:00:00Z'.
                  Defaults to now if not provided.
        time_max: End of date range in RFC 3339 format, e.g. '2026-02-28T23:59:59Z'.
                  If not provided, no upper bound is applied.
        max_results: Maximum number of events to return (1-2500, default 25).
        single_events: If True, expands recurring events into individual instances.
        order_by: Sort order - 'startTime' or 'updated'. Default 'startTime'.

    Returns a JSON array of events with id, summary, start, end, location,
    description, attendees, status, and htmlLink fields.
    """
    service = _get_calendar_service()

    # Default time_min to now in UTC if not specified
    if time_min is None:
        time_min = datetime.now(timezone.utc).isoformat()

    kwargs: dict[str, Any] = {
        "calendarId": calendar_id,
        "maxResults": min(max_results, 2500),
        "singleEvents": single_events,
        "orderBy": order_by,
        "timeMin": time_min,
    }
    if time_max is not None:
        kwargs["timeMax"] = time_max

    result = service.events().list(**kwargs).execute()
    events = result.get("items", [])

    simplified = [_simplify_event(e) for e in events]
    return json.dumps(simplified, indent=2)


# ---------------------------------------------------------------------------
# Tool: get_event
# ---------------------------------------------------------------------------

@mcp.tool()
def get_event(event_id: str, calendar_id: str = "primary") -> str:
    """
    Get full details of a specific calendar event by its ID.

    Args:
        event_id: The event ID (obtain from list_events or search_events).
        calendar_id: Calendar ID containing the event. Default 'primary'.

    Returns a JSON object with full event details.
    """
    service = _get_calendar_service()
    event = service.events().get(calendarId=calendar_id, eventId=event_id).execute()
    return json.dumps(_simplify_event(event, full=True), indent=2)


# ---------------------------------------------------------------------------
# Tool: create_event
# ---------------------------------------------------------------------------

@mcp.tool()
def create_event(
    summary: str,
    start_datetime: str,
    end_datetime: str,
    calendar_id: str = "primary",
    description: Optional[str] = None,
    location: Optional[str] = None,
    attendees: Optional[list[str]] = None,
    timezone: str = "UTC",
    send_notifications: bool = False,
) -> str:
    """
    Create a new event on Google Calendar.

    Args:
        summary: Event title/name (required).
        start_datetime: Start date and time in RFC 3339 format, e.g.
                        '2026-03-15T14:00:00' (local time) or '2026-03-15T14:00:00Z' (UTC).
        end_datetime: End date and time in RFC 3339 format. Must be after start_datetime.
        calendar_id: Calendar to add the event to. Default 'primary'.
        description: Optional event description or notes.
        location: Optional location string (address, room name, video link, etc.).
        attendees: Optional list of attendee email addresses.
        timezone: IANA timezone name for the event, e.g. 'America/New_York'.
                  Used when start/end times don't include a UTC offset.
        send_notifications: Whether to send invitation emails to attendees.

    Returns a JSON object with the created event details including its new ID.
    """
    service = _get_calendar_service()

    event_body: dict[str, Any] = {
        "summary": summary,
        "start": {"dateTime": start_datetime, "timeZone": timezone},
        "end": {"dateTime": end_datetime, "timeZone": timezone},
    }

    if description:
        event_body["description"] = description
    if location:
        event_body["location"] = location
    if attendees:
        event_body["attendees"] = [{"email": addr} for addr in attendees]

    send_updates = "all" if send_notifications else "none"
    created = (
        service.events()
        .insert(calendarId=calendar_id, body=event_body, sendUpdates=send_updates)
        .execute()
    )
    return json.dumps(_simplify_event(created, full=True), indent=2)


# ---------------------------------------------------------------------------
# Tool: update_event
# ---------------------------------------------------------------------------

@mcp.tool()
def update_event(
    event_id: str,
    calendar_id: str = "primary",
    summary: Optional[str] = None,
    start_datetime: Optional[str] = None,
    end_datetime: Optional[str] = None,
    description: Optional[str] = None,
    location: Optional[str] = None,
    attendees: Optional[list[str]] = None,
    timezone: Optional[str] = None,
    send_notifications: bool = False,
) -> str:
    """
    Update an existing calendar event. Only fields explicitly provided are changed;
    omitted fields retain their current values.

    Args:
        event_id: ID of the event to update (from list_events or search_events).
        calendar_id: Calendar containing the event. Default 'primary'.
        summary: New event title.
        start_datetime: New start date/time in RFC 3339 format.
        end_datetime: New end date/time in RFC 3339 format.
        description: New description.
        location: New location.
        attendees: New attendee list (replaces existing attendees entirely).
        timezone: IANA timezone name to apply to updated start/end times.
        send_notifications: Whether to send update notifications to attendees.

    Returns a JSON object with the updated event details.
    """
    service = _get_calendar_service()

    # Fetch the existing event to use as a base (patch strategy)
    existing = service.events().get(calendarId=calendar_id, eventId=event_id).execute()

    # Apply updates selectively - only touch fields the caller specified
    if summary is not None:
        existing["summary"] = summary
    if description is not None:
        existing["description"] = description
    if location is not None:
        existing["location"] = location
    if attendees is not None:
        existing["attendees"] = [{"email": addr} for addr in attendees]

    if start_datetime is not None:
        tz = timezone or existing.get("start", {}).get("timeZone", "UTC")
        existing["start"] = {"dateTime": start_datetime, "timeZone": tz}
    if end_datetime is not None:
        tz = timezone or existing.get("end", {}).get("timeZone", "UTC")
        existing["end"] = {"dateTime": end_datetime, "timeZone": tz}

    send_updates = "all" if send_notifications else "none"
    updated = (
        service.events()
        .update(
            calendarId=calendar_id,
            eventId=event_id,
            body=existing,
            sendUpdates=send_updates,
        )
        .execute()
    )
    return json.dumps(_simplify_event(updated, full=True), indent=2)


# ---------------------------------------------------------------------------
# Tool: delete_event
# ---------------------------------------------------------------------------

@mcp.tool()
def delete_event(
    event_id: str,
    calendar_id: str = "primary",
    send_notifications: bool = False,
) -> str:
    """
    Delete a calendar event permanently. This action cannot be undone.

    Args:
        event_id: ID of the event to delete.
        calendar_id: Calendar containing the event. Default 'primary'.
        send_notifications: Whether to send cancellation notifications to attendees.

    Returns a confirmation message with the deleted event ID.
    """
    service = _get_calendar_service()
    send_updates = "all" if send_notifications else "none"
    service.events().delete(
        calendarId=calendar_id,
        eventId=event_id,
        sendUpdates=send_updates,
    ).execute()
    return json.dumps(
        {"status": "deleted", "event_id": event_id, "calendar_id": calendar_id}
    )


# ---------------------------------------------------------------------------
# Tool: search_events
# ---------------------------------------------------------------------------

@mcp.tool()
def search_events(
    query: str,
    calendar_id: str = "primary",
    time_min: Optional[str] = None,
    time_max: Optional[str] = None,
    max_results: int = 25,
) -> str:
    """
    Search for calendar events using free-text search across event titles,
    descriptions, locations, and attendee names.

    Args:
        query: Free-text search string. Supports simple keywords and phrases.
        calendar_id: Calendar to search. Default 'primary'. Use list_calendars
                     to get IDs for other calendars.
        time_min: Optional start bound in RFC 3339 format, e.g. '2026-01-01T00:00:00Z'.
        time_max: Optional end bound in RFC 3339 format.
        max_results: Maximum results to return (default 25, max 2500).

    Returns a JSON array of matching events, ordered by start time.
    """
    service = _get_calendar_service()

    kwargs: dict[str, Any] = {
        "calendarId": calendar_id,
        "q": query,
        "maxResults": min(max_results, 2500),
        "singleEvents": True,
        "orderBy": "startTime",
    }
    if time_min:
        kwargs["timeMin"] = time_min
    if time_max:
        kwargs["timeMax"] = time_max

    result = service.events().list(**kwargs).execute()
    events = result.get("items", [])

    simplified = [_simplify_event(e) for e in events]
    return json.dumps(simplified, indent=2)


# ---------------------------------------------------------------------------
# Helper: normalize event structure
# ---------------------------------------------------------------------------

def _simplify_event(event: dict, full: bool = False) -> dict:
    """
    Extract and normalize the most useful fields from a raw Google Calendar
    event API response.
    """
    start = event.get("start", {})
    end = event.get("end", {})

    simplified: dict[str, Any] = {
        "id": event.get("id"),
        "summary": event.get("summary", "(No title)"),
        "status": event.get("status"),
        "start": start.get("dateTime") or start.get("date"),
        "end": end.get("dateTime") or end.get("date"),
        "timeZone": start.get("timeZone"),
        "location": event.get("location"),
        "description": event.get("description"),
        "htmlLink": event.get("htmlLink"),
        "attendees": [
            {
                "email": a.get("email"),
                "displayName": a.get("displayName"),
                "responseStatus": a.get("responseStatus"),
            }
            for a in event.get("attendees", [])
        ],
        "organizer": event.get("organizer", {}).get("email"),
        "created": event.get("created"),
        "updated": event.get("updated"),
    }

    if full:
        simplified["recurrence"] = event.get("recurrence")
        simplified["conferenceData"] = event.get("conferenceData")
        simplified["reminders"] = event.get("reminders")
        simplified["visibility"] = event.get("visibility")
        simplified["transparency"] = event.get("transparency")

    return simplified


# ---------------------------------------------------------------------------
# Tool: list_emails
# ---------------------------------------------------------------------------

@mcp.tool()
def list_emails(
    max_results: int = 10,
    label_ids: Optional[list[str]] = None,
    query: str = "",
) -> str:
    """
    List emails from the user's Gmail inbox.

    Args:
        max_results: Maximum number of emails to return (default 10).
        label_ids: List of label IDs to filter by (e.g. ['INBOX', 'UNREAD']).
                   Defaults to ['INBOX'].
        query: Optional Gmail search query to filter results (same syntax as
               search_emails). Leave empty to list recent inbox emails.

    Returns a JSON array of email summaries with id, threadId, from, to,
    subject, date, snippet, and labelIds fields.
    """
    service = _get_gmail_service()

    kwargs: dict[str, Any] = {
        "userId": "me",
        "maxResults": min(max_results, 500),
        "labelIds": label_ids or ["INBOX"],
    }
    if query:
        kwargs["q"] = query

    result = service.users().messages().list(**kwargs).execute()
    message_refs = result.get("messages", [])

    emails = []
    for ref in message_refs:
        msg = (
            service.users()
            .messages()
            .get(userId="me", id=ref["id"], format="metadata",
                 metadataHeaders=["From", "To", "Subject", "Date", "Cc"])
            .execute()
        )
        headers = {
            h["name"].lower(): h["value"]
            for h in msg.get("payload", {}).get("headers", [])
        }
        emails.append({
            "id": msg.get("id"),
            "threadId": msg.get("threadId"),
            "from": headers.get("from", ""),
            "to": headers.get("to", ""),
            "cc": headers.get("cc", ""),
            "subject": headers.get("subject", "(No subject)"),
            "date": headers.get("date", ""),
            "snippet": msg.get("snippet", ""),
            "labelIds": msg.get("labelIds", []),
        })

    return json.dumps(emails, indent=2)


# ---------------------------------------------------------------------------
# Tool: get_email
# ---------------------------------------------------------------------------

@mcp.tool()
def get_email(message_id: str) -> str:
    """
    Get the full content of a specific email by its message ID.

    Args:
        message_id: The Gmail message ID (from list_emails or search_emails).

    Returns a JSON object with id, threadId, from, to, cc, subject, date,
    snippet, labelIds, and the decoded plain-text body.
    """
    service = _get_gmail_service()
    msg = (
        service.users()
        .messages()
        .get(userId="me", id=message_id, format="full")
        .execute()
    )
    return json.dumps(_simplify_email(msg), indent=2)


# ---------------------------------------------------------------------------
# Tool: search_emails
# ---------------------------------------------------------------------------

@mcp.tool()
def search_emails(query: str, max_results: int = 10) -> str:
    """
    Search Gmail using Gmail's search query syntax.

    Args:
        query: Gmail search query string. Supports operators such as:
               from:sender@example.com, to:me, subject:keyword,
               is:unread, has:attachment, after:2026/01/01, before:2026/02/01,
               label:work, in:sent, etc.
        max_results: Maximum number of results to return (default 10).

    Returns a JSON array of matching email summaries with id, threadId,
    from, to, subject, date, snippet, and labelIds fields.
    """
    service = _get_gmail_service()

    result = (
        service.users()
        .messages()
        .list(userId="me", q=query, maxResults=min(max_results, 500))
        .execute()
    )
    message_refs = result.get("messages", [])

    emails = []
    for ref in message_refs:
        msg = (
            service.users()
            .messages()
            .get(userId="me", id=ref["id"], format="metadata",
                 metadataHeaders=["From", "To", "Subject", "Date", "Cc"])
            .execute()
        )
        headers = {
            h["name"].lower(): h["value"]
            for h in msg.get("payload", {}).get("headers", [])
        }
        emails.append({
            "id": msg.get("id"),
            "threadId": msg.get("threadId"),
            "from": headers.get("from", ""),
            "to": headers.get("to", ""),
            "cc": headers.get("cc", ""),
            "subject": headers.get("subject", "(No subject)"),
            "date": headers.get("date", ""),
            "snippet": msg.get("snippet", ""),
            "labelIds": msg.get("labelIds", []),
        })

    return json.dumps(emails, indent=2)


# ---------------------------------------------------------------------------
# Tool: send_email
# ---------------------------------------------------------------------------

@mcp.tool()
def send_email(
    to: str,
    subject: str,
    body: str,
    cc: Optional[str] = None,
    bcc: Optional[str] = None,
) -> str:
    """
    Send an email from the authenticated Gmail account.

    Args:
        to: Recipient email address (or comma-separated addresses).
        subject: Email subject line.
        body: Plain-text email body.
        cc: Optional CC recipients (comma-separated).
        bcc: Optional BCC recipients (comma-separated).

    Returns a JSON object confirming the send with the new message ID and threadId.
    """
    import base64
    from email.mime.text import MIMEText

    service = _get_gmail_service()

    msg = MIMEText(body, "plain", "utf-8")
    msg["To"] = to
    msg["Subject"] = subject
    if cc:
        msg["Cc"] = cc
    if bcc:
        msg["Bcc"] = bcc

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    sent = (
        service.users()
        .messages()
        .send(userId="me", body={"raw": raw})
        .execute()
    )
    return json.dumps(
        {
            "status": "sent",
            "id": sent.get("id"),
            "threadId": sent.get("threadId"),
            "to": to,
            "subject": subject,
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# Tool: reply_to_email
# ---------------------------------------------------------------------------

@mcp.tool()
def reply_to_email(message_id: str, body: str) -> str:
    """
    Reply to an existing email thread.

    Args:
        message_id: The Gmail message ID to reply to.
        body: Plain-text reply body.

    Returns a JSON object confirming the send with the new message ID and threadId.
    """
    import base64
    from email.mime.text import MIMEText

    service = _get_gmail_service()

    # Fetch the original to get thread context and headers
    original = (
        service.users()
        .messages()
        .get(userId="me", id=message_id, format="metadata",
             metadataHeaders=["From", "To", "Subject", "Message-ID", "References"])
        .execute()
    )
    headers = {
        h["name"].lower(): h["value"]
        for h in original.get("payload", {}).get("headers", [])
    }
    thread_id = original.get("threadId")
    original_subject = headers.get("subject", "")
    subject = original_subject if original_subject.lower().startswith("re:") else f"Re: {original_subject}"
    reply_to_addr = headers.get("reply-to") or headers.get("from", "")
    original_message_id = headers.get("message-id", "")
    references = headers.get("references", "")
    if original_message_id:
        references = f"{references} {original_message_id}".strip()

    msg = MIMEText(body, "plain", "utf-8")
    msg["To"] = reply_to_addr
    msg["Subject"] = subject
    if original_message_id:
        msg["In-Reply-To"] = original_message_id
    if references:
        msg["References"] = references

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    sent = (
        service.users()
        .messages()
        .send(userId="me", body={"raw": raw, "threadId": thread_id})
        .execute()
    )
    return json.dumps(
        {
            "status": "sent",
            "id": sent.get("id"),
            "threadId": sent.get("threadId"),
            "subject": subject,
            "to": reply_to_addr,
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# Tool: search_drive_files
# ---------------------------------------------------------------------------

@mcp.tool()
def search_drive_files(
    query: str,
    file_type: Optional[str] = None,
    max_results: int = 20,
) -> str:
    """
    Search Google Drive files by name. Optionally filter by file type.

    Args:
        query: Search string to match against file names.
        file_type: Optional filter — "document" for Google Docs,
                   "spreadsheet" for Google Sheets. Omit for both.
        max_results: Maximum number of results to return (default 20).

    Returns a JSON array of matching files with id, name, mimeType,
    webViewLink, createdTime, modifiedTime, and owners.
    """
    service = _get_drive_service()

    mime_filter = ""
    if file_type == "document":
        mime_filter = " and mimeType = 'application/vnd.google-apps.document'"
    elif file_type == "spreadsheet":
        mime_filter = " and mimeType = 'application/vnd.google-apps.spreadsheet'"

    escaped = query.replace("\\", "\\\\").replace("'", "\\'")
    q = f"name contains '{escaped}'{mime_filter} and trashed = false"

    result = (
        service.files()
        .list(
            q=q,
            pageSize=min(max_results, 100),
            fields="files(id,name,mimeType,webViewLink,createdTime,modifiedTime,owners)",
            orderBy="modifiedTime desc",
        )
        .execute()
    )
    files = result.get("files", [])
    return json.dumps([_simplify_drive_file(f) for f in files], indent=2)


# ---------------------------------------------------------------------------
# Tool: get_document
# ---------------------------------------------------------------------------

@mcp.tool()
def get_document(document_id: str) -> str:
    """
    Read a Google Doc's content as plain text.

    Args:
        document_id: The document ID (from search_drive_files or the URL).

    Returns a JSON object with id, title, body (plain text, truncated
    at 100K characters), and revisionId.
    """
    service = _get_docs_service()
    doc = service.documents().get(documentId=document_id).execute()

    return json.dumps(
        {
            "id": doc.get("documentId"),
            "title": doc.get("title"),
            "body": _extract_document_text(doc),
            "revisionId": doc.get("revisionId"),
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# Tool: create_document
# ---------------------------------------------------------------------------

@mcp.tool()
def create_document(title: str, body: Optional[str] = None) -> str:
    """
    Create a new Google Doc.

    Args:
        title: Document title.
        body: Optional initial text content to insert into the document.

    Returns a JSON object with the new document's id, title, and webViewLink.
    """
    service = _get_docs_service()

    doc = service.documents().create(body={"title": title}).execute()
    doc_id = doc.get("documentId")

    if body:
        service.documents().batchUpdate(
            documentId=doc_id,
            body={
                "requests": [
                    {"insertText": {"location": {"index": 1}, "text": body}}
                ]
            },
        ).execute()

    return json.dumps(
        {
            "id": doc_id,
            "title": doc.get("title"),
            "webViewLink": f"https://docs.google.com/document/d/{doc_id}/edit",
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# Tool: append_to_document
# ---------------------------------------------------------------------------

@mcp.tool()
def append_to_document(document_id: str, text: str) -> str:
    """
    Append text to the end of an existing Google Doc.

    Args:
        document_id: The document ID.
        text: Text to append at the end of the document.

    Returns a JSON object confirming the append with the document id and title.
    """
    service = _get_docs_service()

    # Fetch the document to find the end index
    doc = service.documents().get(documentId=document_id).execute()
    body_content = doc.get("body", {}).get("content", [])

    # The end index of the last structural element is where we insert
    end_index = 1
    if body_content:
        last_element = body_content[-1]
        end_index = last_element.get("endIndex", 1) - 1  # insert before final newline

    if end_index < 1:
        end_index = 1

    service.documents().batchUpdate(
        documentId=document_id,
        body={
            "requests": [
                {"insertText": {"location": {"index": end_index}, "text": text}}
            ]
        },
    ).execute()

    return json.dumps(
        {
            "status": "appended",
            "id": doc.get("documentId"),
            "title": doc.get("title"),
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# Tool: rename_document
# ---------------------------------------------------------------------------

@mcp.tool()
def rename_document(document_id: str, new_title: str) -> str:
    """
    Rename an existing Google Doc.

    Args:
        document_id: The document ID.
        new_title: The new title for the document.

    Returns a JSON object confirming the rename with the document id and new title.
    """
    drive_service = _get_drive_service()
    updated = drive_service.files().update(
        fileId=document_id,
        body={"name": new_title},
        fields="id,name",
    ).execute()

    return json.dumps(
        {
            "status": "renamed",
            "id": updated.get("id"),
            "title": updated.get("name"),
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# Tool: get_spreadsheet
# ---------------------------------------------------------------------------

@mcp.tool()
def get_spreadsheet(spreadsheet_id: str) -> str:
    """
    Get metadata about a Google Spreadsheet including its sheets.

    Args:
        spreadsheet_id: The spreadsheet ID (from search_drive_files or the URL).

    Returns a JSON object with title, locale, and an array of sheets
    with name, sheetId, and row/column counts.
    """
    service = _get_sheets_service()
    ss = service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()

    sheets = []
    for sheet in ss.get("sheets", []):
        props = sheet.get("properties", {})
        grid = props.get("gridProperties", {})
        sheets.append({
            "sheetId": props.get("sheetId"),
            "name": props.get("title"),
            "rowCount": grid.get("rowCount"),
            "columnCount": grid.get("columnCount"),
        })

    return json.dumps(
        {
            "id": ss.get("spreadsheetId"),
            "title": ss.get("properties", {}).get("title"),
            "locale": ss.get("properties", {}).get("locale"),
            "webViewLink": ss.get("spreadsheetUrl"),
            "sheets": sheets,
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# Tool: read_sheet_values
# ---------------------------------------------------------------------------

@mcp.tool()
def read_sheet_values(spreadsheet_id: str, range: str) -> str:
    """
    Read values from a Google Spreadsheet range.

    Args:
        spreadsheet_id: The spreadsheet ID.
        range: A1 notation range, e.g. 'Sheet1!A1:D10' or 'Sheet1'.

    Returns a JSON object with the range and a 2D array of values.
    """
    service = _get_sheets_service()
    result = (
        service.spreadsheets()
        .values()
        .get(spreadsheetId=spreadsheet_id, range=range)
        .execute()
    )
    return json.dumps(
        {
            "range": result.get("range"),
            "values": result.get("values", []),
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# Tool: create_spreadsheet
# ---------------------------------------------------------------------------

@mcp.tool()
def create_spreadsheet(
    title: str,
    sheet_data: Optional[list[list[str]]] = None,
    sheet_name: str = "Sheet1",
) -> str:
    """
    Create a new Google Spreadsheet with optional initial data.

    Args:
        title: Spreadsheet title.
        sheet_data: Optional 2D array of initial data (rows of values).
                    Numbers, dates, and formulas are parsed automatically.
        sheet_name: Name for the first sheet (default 'Sheet1').

    Returns a JSON object with the new spreadsheet's id, title, and webViewLink.
    """
    service = _get_sheets_service()

    body: dict[str, Any] = {
        "properties": {"title": title},
        "sheets": [{"properties": {"title": sheet_name}}],
    }
    ss = service.spreadsheets().create(body=body).execute()
    ss_id = ss.get("spreadsheetId")

    if sheet_data:
        service.spreadsheets().values().update(
            spreadsheetId=ss_id,
            range=f"{sheet_name}!A1",
            valueInputOption="USER_ENTERED",
            body={"values": sheet_data},
        ).execute()

    return json.dumps(
        {
            "id": ss_id,
            "title": ss.get("properties", {}).get("title"),
            "webViewLink": ss.get("spreadsheetUrl"),
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# Tool: update_sheet_values
# ---------------------------------------------------------------------------

@mcp.tool()
def update_sheet_values(
    spreadsheet_id: str,
    range: str,
    values: list[list[str]],
    value_input_option: str = "USER_ENTERED",
) -> str:
    """
    Write values to a range in a Google Spreadsheet (overwrites existing data).

    Args:
        spreadsheet_id: The spreadsheet ID.
        range: A1 notation range, e.g. 'Sheet1!A1:D10'.
        values: 2D array of values to write (rows of values).
        value_input_option: How to interpret input — 'USER_ENTERED' (default,
                            parses numbers/dates/formulas) or 'RAW'.

    Returns a JSON object with the updated range and cell counts.
    """
    service = _get_sheets_service()
    result = (
        service.spreadsheets()
        .values()
        .update(
            spreadsheetId=spreadsheet_id,
            range=range,
            valueInputOption=value_input_option,
            body={"values": values},
        )
        .execute()
    )
    return json.dumps(
        {
            "updatedRange": result.get("updatedRange"),
            "updatedRows": result.get("updatedRows"),
            "updatedColumns": result.get("updatedColumns"),
            "updatedCells": result.get("updatedCells"),
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# Tool: append_sheet_rows
# ---------------------------------------------------------------------------

@mcp.tool()
def append_sheet_rows(
    spreadsheet_id: str,
    range: str,
    rows: list[list[str]],
    value_input_option: str = "USER_ENTERED",
) -> str:
    """
    Append rows after the last row with data in a Google Spreadsheet.

    Args:
        spreadsheet_id: The spreadsheet ID.
        range: A1 notation range indicating the table to append to,
               e.g. 'Sheet1!A:D' or 'Sheet1'.
        rows: 2D array of rows to append.
        value_input_option: How to interpret input — 'USER_ENTERED' (default)
                            or 'RAW'.

    Returns a JSON object with the updated range and cell counts.
    """
    service = _get_sheets_service()
    result = (
        service.spreadsheets()
        .values()
        .append(
            spreadsheetId=spreadsheet_id,
            range=range,
            valueInputOption=value_input_option,
            insertDataOption="INSERT_ROWS",
            body={"values": rows},
        )
        .execute()
    )
    updates = result.get("updates", {})
    return json.dumps(
        {
            "tableRange": result.get("tableRange"),
            "updatedRange": updates.get("updatedRange"),
            "updatedRows": updates.get("updatedRows"),
            "updatedColumns": updates.get("updatedColumns"),
            "updatedCells": updates.get("updatedCells"),
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    mcp.run()
