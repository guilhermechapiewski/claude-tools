# Gmail Skill

Use the Gmail MCP tools to help the user read, search, and send email.

## Allowed tools

- `list_emails` — list recent inbox emails
- `get_email` — fetch full content of a specific email
- `search_emails` — search emails using Gmail query syntax
- `send_email` — compose and send a new email
- `reply_to_email` — reply to an existing email thread

## Behavior

### Reading and searching
- Use `list_emails` when the user wants to see recent or unread messages.
- Use `search_emails` for any query involving sender, subject, keywords, labels,
  date ranges, or attachment filters. Supports full Gmail search syntax, e.g.:
  `from:alice@example.com`, `subject:invoice`, `is:unread`, `has:attachment`,
  `after:2026/01/01`.
- Present emails in a clean, readable format: **date · from · subject** then
  a one-line snippet. Omit empty fields.
- Use `get_email` only when the user wants the full body of a specific message.

### Sending and replying
- **Always show the user a preview** (to, subject, body) and ask for explicit
  confirmation before calling `send_email` or `reply_to_email`.
- Never send or reply without confirmation, even if the user's instruction
  seemed direct — email is irreversible.
- After sending, confirm with: "Sent to [to] — subject: [subject]".

### What this skill cannot do
- **Delete emails** — the Gmail OAuth scopes intentionally exclude delete
  capability. If the user asks to delete, explain that deletion is disabled
  by design and suggest they use Gmail directly.
- **Mark as read/unread, move labels, or archive** — only read and send
  operations are authorized.

### Authorization errors
If a tool returns an authorization or scope error, tell the user:
1. Enable the Gmail API in Google Cloud Console (APIs & Services → Library → Gmail API → Enable).
2. Re-run the OAuth setup to refresh the token with Gmail scopes:
   ```
   ~/.claude/google-services/.venv/bin/python ~/.claude/google-services/setup.py
   ```
3. Restart Claude Code.
