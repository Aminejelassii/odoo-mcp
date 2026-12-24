# odoo-mcp

An MCP server that lets a language model query an Odoo database, and not change one.

Connecting a model to an ERP is easy. The hard part is that an ERP is also a ledger,
and a model that can call `unlink` on `account.move` is one confident hallucination
away from a very bad afternoon. This server is built around that problem: it is
read-only by default, it refuses any method it does not recognise as a read, and it
can be pinned to an explicit list of models.

## What it does

Five tools, ordered so a model can find its way around a database it has never seen:

| Tool | What it answers |
|---|---|
| `odoo_list_models` | What is this model actually called? |
| `odoo_inspect_model` | What fields does it have, and what do they point at? |
| `odoo_search` | Which records match, and what is on them? |
| `odoo_count` | How many match? |
| `odoo_group` | What is the total per salesperson, per month, per state? |

Discovery comes first on purpose. A model that has to guess field names writes
`customer = true` and gets an error; a model that has read the schema writes
`[["customer_rank", ">", 0]]` and gets an answer.

## Safety

Three layers, each of which can stand on its own.

**Read-only by default.** Writes are refused unless `ODOO_MCP_READ_ONLY=false` is
set deliberately. The check is an allow-list of read methods, not a deny-list of
write ones, so a method nobody anticipated is refused rather than waved through.

**An optional allow-list of models.** Set `ODOO_MCP_ALLOWED_MODELS` and everything
else becomes invisible, `ir.config_parameter` and `res.users` included.

**Odoo's own access rules.** The server authenticates as a real Odoo user and every
call goes through `execute_kw`, so record rules and field-level access still apply.
Give that user the narrowest role that does the job. Nothing here can grant more
access than the account you connect with.

The tools also declare `readOnlyHint` so a client can show them as safe to run
without asking each time.

## Why the output looks the way it does

Odoo's JSON is shaped for a web client. A many-to-one arrives as `[7, "Deco Addict"]`,
every empty field arrives as `false` whatever its type, and a description arrives
with its HTML. Passed straight through, a page of records costs a few thousand
tokens and most of them say nothing.

So results are flattened to `field: value` lines, empty fields are dropped, HTML is
stripped, long text is cut on a word boundary with a note saying how much was
removed, and relations are rendered as `Deco Addict (#7)` so the model keeps the id
it needs to act on the record later. Result sets are capped, and when records are
held back the header says so rather than letting the model assume it saw everything.

## Install

```bash
pip install -e .
```

## Configure

The server is started by an MCP client, which passes environment variables.

| Variable | Required | Default | |
|---|---|---|---|
| `ODOO_URL` | yes | | `https://example.odoo.com` |
| `ODOO_DB` | yes | | database name |
| `ODOO_USERNAME` | yes | | the login of the account to connect as |
| `ODOO_API_KEY` | one of the two | | preferred over the password |
| `ODOO_PASSWORD` | one of the two | | |
| `ODOO_MCP_READ_ONLY` | no | `true` | `false` allows writes |
| `ODOO_MCP_ALLOWED_MODELS` | no | all | `res.partner,crm.lead` |
| `ODOO_MCP_MAX_RECORDS` | no | `50` | capped at 200 |

Generate the API key in Odoo under *Preferences > Account Security > New API Key*,
rather than using the account password.

### Claude Desktop

```json
{
  "mcpServers": {
    "odoo": {
      "command": "odoo-mcp",
      "env": {
        "ODOO_URL": "https://example.odoo.com",
        "ODOO_DB": "example",
        "ODOO_USERNAME": "someone@example.com",
        "ODOO_API_KEY": "...",
        "ODOO_MCP_ALLOWED_MODELS": "res.partner,sale.order,product.template"
      }
    }
  }
}
```

## Asking it things

Once connected, questions are asked in plain language and the model builds the
domain:

- *Which customers in Belgium ordered more than 10 000 € last quarter?*
- *What is the total of the open invoices, by salesperson?*
- *Show me the fields on `sale.order.line`.*

## Compatibility

Tested against Odoo 17 and 19 over XML-RPC, which has been stable across versions
for a long time. Python 3.11 or newer. Built on the `mcp` SDK 2.x, where the server
class is `MCPServer`; the 1.x name `FastMCP` will not work.

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

The tests run without an Odoo instance. The guardrails are tested by asserting that
they raise before a connection is ever opened, which is also the property that
matters: a refused call must cost nothing and reach nothing.

## Licence

MIT.
