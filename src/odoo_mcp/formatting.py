"""Turning Odoo records into text a language model can actually use.

Odoo's JSON is shaped for a web client, not for a reader. A many2one arrives as
``[7, "Deco Addict"]``, an empty field arrives as ``False`` rather than null, and
an HTML description arrives with its markup. Passed through untouched, a page of
records costs several thousand tokens and most of them carry nothing.

So the rules here are: drop what is empty, flatten relations to something
readable, shorten long text, and keep the record id, which is the one field the
model needs to act on anything later.
"""

from __future__ import annotations

import re
from typing import Any

MAX_TEXT = 300
TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")


def strip_html(value: str) -> str:
    """Odoo stores rich text as HTML. The markup is noise for a reader."""
    return SPACE_RE.sub(" ", TAG_RE.sub(" ", value)).strip()


def shorten(value: str, limit: int = MAX_TEXT) -> str:
    if len(value) <= limit:
        return value
    # Cut on a word boundary when one is close, so the tail is not a half word.
    cut = value.rfind(" ", 0, limit)
    if cut < limit - 40:
        cut = limit
    return value[:cut].rstrip() + f"... [{len(value) - cut} more characters]"


def render_value(value: Any) -> str | None:
    """One field value as text, or None when there is nothing worth printing."""
    # Odoo uses False for every empty value, whatever the field type. An actual
    # boolean False on a boolean field is meaningful, but we cannot tell the two
    # apart from the value alone, and a field that is off is rarely what the
    # reader is looking for.
    if value is False or value is None or value == "":
        return None

    if value is True:
        return "yes"

    # many2one: [id, display_name]
    if (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[0], int)
        and isinstance(value[1], str)
    ):
        return f"{value[1]} (#{value[0]})"

    # x2many: a list of ids
    if isinstance(value, list):
        if not value:
            return None
        if len(value) <= 10:
            return ", ".join(str(item) for item in value)
        head = ", ".join(str(item) for item in value[:10])
        return f"{head}, ... ({len(value)} in total)"

    if isinstance(value, str):
        text = strip_html(value) if "<" in value and ">" in value else value
        return shorten(text) or None

    return str(value)


def render_record(record: dict[str, Any]) -> str:
    """One record as indented ``field: value`` lines, id first."""
    lines = []
    if "id" in record:
        lines.append(f"  id: {record['id']}")
    for name, value in record.items():
        if name == "id":
            continue
        # read_group adds its own keys to each group. The count is an answer; the
        # others, such as __domain, are plumbing for the web client.
        if name == "__count":
            name = "count"
        elif name.startswith("__"):
            continue
        rendered = render_value(value)
        if rendered is not None:
            lines.append(f"  {name}: {rendered}")
    return "\n".join(lines) if lines else "  (all fields empty)"


def render_records(model: str, records: list[dict[str, Any]], total: int | None = None) -> str:
    """A result set as text, with a header saying what was and was not returned."""
    if not records:
        return f"No {model} record matches."

    shown = len(records)
    if total is not None and total > shown:
        header = f"{shown} of {total} {model} records (narrow the domain to see others):"
    else:
        header = f"{shown} {model} record{'s' if shown > 1 else ''}:"

    blocks = [render_record(record) for record in records]
    return header + "\n\n" + "\n\n".join(blocks)


def render_fields(model: str, fields: dict[str, dict[str, Any]]) -> str:
    """A model's schema, one line per field: name, type, label, and the target."""
    if not fields:
        return f"{model} exposes no readable field to this user."

    lines = [f"{len(fields)} fields on {model}:"]
    for name in sorted(fields):
        spec = fields[name]
        kind = spec.get("type", "?")
        label = spec.get("string", "")
        parts = [f"  {name} ({kind})"]
        if label and label.lower() != name.replace("_", " ").lower():
            parts.append(f"- {label}")
        if relation := spec.get("relation"):
            parts.append(f"-> {relation}")
        if spec.get("required"):
            parts.append("[required]")
        if spec.get("readonly"):
            parts.append("[readonly]")
        if selection := spec.get("selection"):
            values = ", ".join(str(item[0]) for item in selection[:8] if item)
            if values:
                parts.append(f"[{values}]")
        lines.append(" ".join(parts))
    return "\n".join(lines)
