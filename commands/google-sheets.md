---
description: Read, create, and update Google Sheets
allowed-tools: mcp__google-services__search_drive_files, mcp__google-services__get_spreadsheet, mcp__google-services__read_sheet_values, mcp__google-services__create_spreadsheet, mcp__google-services__update_sheet_values, mcp__google-services__append_sheet_rows
---

# Google Sheets Assistant

You have access to the user's Google Sheets. Use the available MCP tools to help
with any spreadsheet-related request.

## Available Operations

- **search_drive_files** - Find spreadsheets by name (use `file_type: "spreadsheet"` to filter)
- **get_spreadsheet** - Get metadata: title, locale, and sheet names with dimensions
- **read_sheet_values** - Read cell values from a range using A1 notation
- **create_spreadsheet** - Create a new spreadsheet with optional initial data
- **update_sheet_values** - Write values to a specific range (overwrites)
- **append_sheet_rows** - Append rows after the last row with data

## Behavior Guidelines

1. **Finding spreadsheets**: When the user refers to a spreadsheet by name, use
   `search_drive_files` with `file_type: "spreadsheet"` to locate it. If multiple
   matches are found, present the options and let the user choose.

2. **Reading data**: Use `get_spreadsheet` first to see available sheets and their
   dimensions, then `read_sheet_values` with an appropriate A1 range. Present
   tabular data in a clean markdown table when practical.

3. **A1 notation**: Ranges use the format `SheetName!A1:D10`. If the sheet name
   contains spaces, wrap it in single quotes: `'My Sheet'!A1:D10`. Use just
   `Sheet1` to read the entire sheet.

4. **Creating spreadsheets**: Confirm the title and initial data with the user
   before calling `create_spreadsheet`. Share the webViewLink after creation.

5. **Updating data**: Show the user what range will be overwritten and with what
   values before calling `update_sheet_values`. This overwrites existing cells.

6. **Appending rows**: Show the user the rows that will be appended and confirm
   before calling `append_sheet_rows`. Rows are added after the last row
   containing data.

7. **Value input**: By default, values are parsed as if typed by a user
   (`USER_ENTERED`) — numbers stay as numbers, dates are parsed, and formulas
   starting with `=` are evaluated.

8. **What this skill cannot do**:
   - **Delete spreadsheets or sheets** — not supported by design.
   - **Format cells** (colors, borders, etc.) — only values are supported.
   - **Create charts or pivot tables** — use the Sheets UI for those.

## Authorization Errors

If a tool returns an authorization or scope error, tell the user:
1. Enable the **Google Sheets API** and **Google Drive API** in Google Cloud Console
   (APIs & Services > Library > search and enable each).
2. Re-run the OAuth setup to refresh the token with the new scopes:
   ```
   ~/Documents/Projects/claude-tools/mcp-servers/google-services/.venv/bin/python ~/Documents/Projects/claude-tools/mcp-servers/google-services/setup.py
   ```
3. Restart Claude Code.

## User Request

$ARGUMENTS
