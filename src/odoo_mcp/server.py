"""The MCP server: the tools a language model is allowed to call on an Odoo database.

Five tools, and the shape of them matters more than the count. A model that can
only run ``search_read`` has to guess field names; a model that can list models
and inspect a schema first will get the domain right on the second try instead
of the fifth. So discovery comes before reading, and writing is off unless the
operator turns it on.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .config import ConfigError, load_odoo_config, max_records
from .formatting import render_fields, render_records
from .odoo_client import OdooClient, OdooError

server = MCPServer(
    name="odoo",
    instructions=(
        "Query an Odoo database. Call odoo_list_models to find the technical name "
        "of a model, then odoo_inspect_model to see its fields before building a "
        "domain. Domains are Odoo's own list-of-triples syntax, passed as JSON, "
        'for example [["customer_rank", ">", 0]].'
    ),
)

_client: OdooClient | None = None


def get_client() -> OdooClient:
    """One client for the process, built on first use so that a bad environment
    surfaces as a tool error the model can read, not a crash at import time."""
    global _client
    if _client is None:
        _client = OdooClient(load_odoo_config())
    return _client


def _parse_domain(domain: str | None) -> list[Any]:
    if not domain or not domain.strip():
        return []
    try:
        parsed = json.loads(domain)
    except json.JSONDecodeError as exc:
        raise OdooError(
            f"domain is not valid JSON ({exc.msg}). Example: "
            '[["state", "=", "sale"], ["amount_total", ">", 1000]]'
        ) from exc
    if not isinstance(parsed, list):
        raise OdooError('domain must be a JSON list of triples, for example [["id", ">", 0]]')
    return parsed


def _parse_fields(fields: str | None) -> list[str]:
    if not fields or not fields.strip():
        return []
    return [name.strip() for name in fields.split(",") if name.strip()]


def _guard(call):
    """Turn our own exceptions into readable tool output.

    An MCP tool that raises gives the model a stack trace; one that returns a
    sentence gives it something to act on. Everything unexpected still raises,
    because silently swallowing a real bug helps nobody.
    """
    try:
        return call()
    except (OdooError, ConfigError) as exc:
        return f"Error: {exc}"


READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)


@server.tool(
    description="List the models in the database, optionally filtered by a substring "
    "of the technical name. Start here when you do not know what a model is called.",
    annotations=READ_ONLY,
)
def odoo_list_models(contains: str = "") -> str:
    def run() -> str:
        records, total = get_client().list_models(contains.strip(), max_records())
        if not records:
            return f"No model matches {contains!r}."
        shown = len(records)
        if total > shown:
            lines = [f"{shown} of {total} models (use contains to see others):"]
        else:
            lines = [f"{shown} model{'s' if shown > 1 else ''}:"]
        lines += [f"  {item['model']} - {item['name']}" for item in records]
        return "\n".join(lines)

    return _guard(run)


@server.tool(
    description="Show the fields of a model: name, type, label, target model for "
    "relations, and the values of selection fields. Call this before writing a domain.",
    annotations=READ_ONLY,
)
def odoo_inspect_model(model: str) -> str:
    def run() -> str:
        fields = get_client().execute(
            model,
            "fields_get",
            [],
            {"attributes": ["string", "type", "relation", "required", "readonly", "selection"]},
        )
        return render_fields(model, fields)

    return _guard(run)


@server.tool(
    description="Search records and read their fields. Domain is Odoo's list-of-triples "
    "syntax as JSON. Leave fields empty for a sensible default set rather than every column.",
    annotations=READ_ONLY,
)
def odoo_search(
    model: str,
    domain: str = "",
    fields: str = "",
    limit: int = 0,
    order: str = "",
) -> str:
    def run() -> str:
        parsed = _parse_domain(domain)
        ceiling = max_records()
        wanted = limit if limit > 0 else ceiling
        effective = min(wanted, ceiling)

        kwargs: dict[str, Any] = {"limit": effective}
        if selected := _parse_fields(fields):
            kwargs["fields"] = selected
        if order.strip():
            kwargs["order"] = order.strip()

        client = get_client()
        records = client.execute(model, "search_read", [parsed], kwargs)
        total = client.execute(model, "search_count", [parsed])
        return render_records(model, records, total)

    return _guard(run)


@server.tool(
    description="Count the records matching a domain, without reading them. "
    "Cheaper than a search when the number is the answer.",
    annotations=READ_ONLY,
)
def odoo_count(model: str, domain: str = "") -> str:
    def run() -> str:
        parsed = _parse_domain(domain)
        total = get_client().execute(model, "search_count", [parsed])
        return f"{total} {model} record{'s' if total != 1 else ''} match."

    return _guard(run)


@server.tool(
    description="Group records and aggregate them, the equivalent of a SQL GROUP BY. "
    "groupby and aggregates are comma-separated field names.",
    annotations=READ_ONLY,
)
def odoo_group(model: str, groupby: str, aggregates: str = "", domain: str = "") -> str:
    def run() -> str:
        groups = _parse_fields(groupby)
        if not groups:
            return "Error: groupby needs at least one field name."
        ceiling = max_records()
        kwargs: dict[str, Any] = {
            "domain": _parse_domain(domain),
            "fields": _parse_fields(aggregates),
            "groupby": groups,
            # One more than we show, the only way to know that groups were held back.
            "limit": ceiling + 1,
            # Odoo's default is lazy: it groups by the first field and ignores the rest.
            "lazy": False,
        }
        rows = get_client().execute(model, "read_group", [], kwargs)
        text = render_records(f"{model} grouped by {', '.join(groups)}", rows[:ceiling])
        if len(rows) > ceiling:
            text += (
                f"\n\nOnly the first {ceiling} groups are shown. Narrow the domain to see others."
            )
        return text

    return _guard(run)


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
