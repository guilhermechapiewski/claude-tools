"""Unit tests for helper functions in server.py."""

import base64

from server import (
    _decode_email_body,
    _extract_document_text,
    _simplify_drive_file,
    _simplify_email,
    _simplify_event,
)


# ---------------------------------------------------------------------------
# _extract_document_text
# ---------------------------------------------------------------------------


class TestExtractDocumentText:
    def test_multi_paragraph(self):
        doc = {
            "body": {
                "content": [
                    {
                        "paragraph": {
                            "elements": [
                                {"textRun": {"content": "Hello "}}
                            ]
                        }
                    },
                    {
                        "paragraph": {
                            "elements": [
                                {"textRun": {"content": "world\n"}}
                            ]
                        }
                    },
                ]
            }
        }
        assert _extract_document_text(doc) == "Hello world\n"

    def test_skips_non_text_run_elements(self):
        doc = {
            "body": {
                "content": [
                    {"sectionBreak": {}},
                    {
                        "paragraph": {
                            "elements": [
                                {"inlineObjectElement": {"inlineObjectId": "x"}},
                                {"textRun": {"content": "after break"}},
                            ]
                        }
                    },
                ]
            }
        }
        assert _extract_document_text(doc) == "after break"

    def test_truncation_mid_element(self):
        doc = {
            "body": {
                "content": [
                    {
                        "paragraph": {
                            "elements": [
                                {"textRun": {"content": "abcdefghij"}}
                            ]
                        }
                    },
                    {
                        "paragraph": {
                            "elements": [
                                {"textRun": {"content": "klmnop"}}
                            ]
                        }
                    },
                ]
            }
        }
        result = _extract_document_text(doc, max_chars=12)
        assert result == "abcdefghijkl"
        assert len(result) == 12

    def test_empty_doc(self):
        assert _extract_document_text({}) == ""
        assert _extract_document_text({"body": {}}) == ""
        assert _extract_document_text({"body": {"content": []}}) == ""


# ---------------------------------------------------------------------------
# _simplify_drive_file
# ---------------------------------------------------------------------------


class TestSimplifyDriveFile:
    def test_all_fields_mapped(self):
        raw = {
            "id": "abc123",
            "name": "My Doc",
            "mimeType": "application/vnd.google-apps.document",
            "webViewLink": "https://docs.google.com/document/d/abc123",
            "createdTime": "2026-01-01T00:00:00Z",
            "modifiedTime": "2026-02-01T12:00:00Z",
            "owners": [{"emailAddress": "user@example.com", "displayName": "User"}],
        }
        result = _simplify_drive_file(raw)
        assert result == {
            "id": "abc123",
            "name": "My Doc",
            "mimeType": "application/vnd.google-apps.document",
            "webViewLink": "https://docs.google.com/document/d/abc123",
            "createdTime": "2026-01-01T00:00:00Z",
            "modifiedTime": "2026-02-01T12:00:00Z",
            "owners": ["user@example.com"],
        }

    def test_missing_optional_fields(self):
        result = _simplify_drive_file({})
        assert result["id"] is None
        assert result["name"] is None
        assert result["owners"] == []

    def test_owner_displayname_fallback(self):
        raw = {"owners": [{"displayName": "Fallback Name"}]}
        result = _simplify_drive_file(raw)
        assert result["owners"] == ["Fallback Name"]


# ---------------------------------------------------------------------------
# _simplify_event
# ---------------------------------------------------------------------------


class TestSimplifyEvent:
    SAMPLE_EVENT = {
        "id": "evt1",
        "summary": "Team Standup",
        "status": "confirmed",
        "start": {"dateTime": "2026-03-01T09:00:00-05:00", "timeZone": "America/New_York"},
        "end": {"dateTime": "2026-03-01T09:30:00-05:00"},
        "location": "Room 42",
        "description": "Daily sync",
        "htmlLink": "https://calendar.google.com/event?eid=evt1",
        "attendees": [
            {"email": "a@x.com", "displayName": "Alice", "responseStatus": "accepted"}
        ],
        "organizer": {"email": "org@x.com"},
        "created": "2026-01-01T00:00:00Z",
        "updated": "2026-02-01T00:00:00Z",
        "recurrence": ["RRULE:FREQ=DAILY"],
        "conferenceData": {"entryPoints": []},
        "reminders": {"useDefault": True},
        "visibility": "default",
        "transparency": "opaque",
    }

    def test_basic_fields(self):
        result = _simplify_event(self.SAMPLE_EVENT)
        assert result["id"] == "evt1"
        assert result["summary"] == "Team Standup"
        assert result["start"] == "2026-03-01T09:00:00-05:00"
        assert result["timeZone"] == "America/New_York"
        assert result["attendees"] == [
            {"email": "a@x.com", "displayName": "Alice", "responseStatus": "accepted"}
        ]
        assert result["organizer"] == "org@x.com"

    def test_full_false_excludes_extra_fields(self):
        result = _simplify_event(self.SAMPLE_EVENT, full=False)
        assert "recurrence" not in result
        assert "conferenceData" not in result
        assert "reminders" not in result
        assert "visibility" not in result
        assert "transparency" not in result

    def test_full_true_includes_extra_fields(self):
        result = _simplify_event(self.SAMPLE_EVENT, full=True)
        assert result["recurrence"] == ["RRULE:FREQ=DAILY"]
        assert result["conferenceData"] == {"entryPoints": []}
        assert result["reminders"] == {"useDefault": True}
        assert result["visibility"] == "default"
        assert result["transparency"] == "opaque"

    def test_all_day_event_uses_date(self):
        event = {
            "start": {"date": "2026-03-01"},
            "end": {"date": "2026-03-02"},
        }
        result = _simplify_event(event)
        assert result["start"] == "2026-03-01"
        assert result["end"] == "2026-03-02"

    def test_missing_summary_defaults(self):
        result = _simplify_event({})
        assert result["summary"] == "(No title)"


# ---------------------------------------------------------------------------
# _simplify_email
# ---------------------------------------------------------------------------


def _b64(text: str) -> str:
    """Encode text as URL-safe base64 (no padding), matching Gmail format."""
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


class TestSimplifyEmail:
    def test_headers_normalized(self):
        msg = {
            "id": "msg1",
            "threadId": "t1",
            "snippet": "preview",
            "labelIds": ["INBOX"],
            "payload": {
                "mimeType": "text/plain",
                "headers": [
                    {"name": "From", "value": "alice@x.com"},
                    {"name": "To", "value": "bob@x.com"},
                    {"name": "Subject", "value": "Hello"},
                    {"name": "Date", "value": "Mon, 1 Jan 2026 00:00:00 +0000"},
                ],
                "body": {"data": _b64("body text")},
            },
        }
        result = _simplify_email(msg)
        assert result["from"] == "alice@x.com"
        assert result["subject"] == "Hello"
        assert result["body"] == "body text"

    def test_missing_subject_defaults(self):
        msg = {"payload": {"headers": [], "mimeType": "text/plain", "body": {}}}
        result = _simplify_email(msg)
        assert result["subject"] == "(No subject)"

    def test_empty_msg(self):
        result = _simplify_email({})
        assert result["id"] is None
        assert result["subject"] == "(No subject)"
        assert result["body"] == ""


# ---------------------------------------------------------------------------
# _decode_email_body
# ---------------------------------------------------------------------------


class TestDecodeEmailBody:
    def test_plain_text(self):
        payload = {
            "mimeType": "text/plain",
            "body": {"data": _b64("Hello plain")},
        }
        assert _decode_email_body(payload) == "Hello plain"

    def test_html_strips_tags(self):
        payload = {
            "mimeType": "text/html",
            "body": {"data": _b64("<p>Hello <b>html</b></p>")},
        }
        result = _decode_email_body(payload)
        assert "<" not in result
        assert "Hello" in result
        assert "html" in result

    def test_multipart_prefers_plain(self):
        payload = {
            "mimeType": "multipart/alternative",
            "parts": [
                {
                    "mimeType": "text/html",
                    "body": {"data": _b64("<p>html</p>")},
                },
                {
                    "mimeType": "text/plain",
                    "body": {"data": _b64("plain wins")},
                },
            ],
        }
        assert _decode_email_body(payload) == "plain wins"

    def test_multipart_falls_back_to_html(self):
        payload = {
            "mimeType": "multipart/alternative",
            "parts": [
                {
                    "mimeType": "text/html",
                    "body": {"data": _b64("<p>only html</p>")},
                },
            ],
        }
        result = _decode_email_body(payload)
        assert "only html" in result

    def test_empty_payload(self):
        assert _decode_email_body({}) == ""
        assert _decode_email_body({"mimeType": "text/plain", "body": {}}) == ""

    def test_recursive_multipart(self):
        payload = {
            "mimeType": "multipart/mixed",
            "parts": [
                {
                    "mimeType": "multipart/alternative",
                    "parts": [
                        {
                            "mimeType": "text/plain",
                            "body": {"data": _b64("nested plain")},
                        },
                    ],
                },
            ],
        }
        assert _decode_email_body(payload) == "nested plain"
