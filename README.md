# odoo-mcp

[![CI](https://github.com/Aminejelassii/odoo-mcp/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Aminejelassii/odoo-mcp/actions/workflows/ci.yml?query=branch%3Amain)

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

**An optional allow-list of models.** Set `ODOO_MCP_ALLOWED_MODELS` and no other model
can be queried, `ir.config_parameter` and `res.users` included. That covers going
through a relation: `country_id.code`, the `any` operator and matching a relation by
text are refused, so filter relations by id. The display name of a related record still
shows, because Odoo returns it with the relation: `user_id: Marc Demo (#5)`.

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

## Example session

Real output, copied from the server running over stdio against a local Odoo 19 with
the Sales and CRM demo data. The only edits are the cuts, marked `[... n lines cut ...]`.

Find the model:

```text
> odoo_list_models(contains='sale.order')

5 models:
  sale.order - Sales Order
  sale.order.discount - Discount Wizard
  sale.order.line - Sales Order Line
  sale.order.template - Quotation Template
  sale.order.template.line - Quotation Template Line
```

Read its schema:

```text
> odoo_inspect_model(model='sale.order')

102 fields on sale.order:
  [... 13 lines cut ...]
  amount_invoiced (monetary) - Already invoiced [readonly]
  amount_paid (float) - Payment Transactions Amount [readonly]
  amount_tax (monetary) - Taxes [readonly]
  amount_to_invoice (monetary) - Un-invoiced Balance [readonly]
  amount_total (monetary) - Total [readonly]
  amount_undiscounted (float) - Amount Before Discount [readonly]
  amount_untaxed (monetary) - Untaxed Amount [readonly]
  [... 13 lines cut ...]
  date_order (datetime) - Order Date [required]
  [... 31 lines cut ...]
  order_line (one2many) - Order Lines -> sale.order.line
  [... 2 lines cut ...]
  partner_id (many2one) - Customer -> res.partner [required]
  [... 19 lines cut ...]
  state (selection) - Status [readonly] [draft, sent, sale, cancel]
  [... 8 lines cut ...]
  user_id (many2one) - Salesperson -> res.users
  [... 4 lines cut ...]
```

Search, count, and group:

```text
> odoo_search(model='res.partner', domain='[["is_company", "=", true], ["country_id.code", "=", "US"]]', fields='name,city,country_id,email,phone', limit=3, order='name')

3 of 8 res.partner records (narrow the domain to see others):

  id: 9
  name: Acme Corporation
  city: Pleasant Hill
  country_id: United States (#233)
  email: info@agrolait.com
  phone: (603)-996-3829

  id: 15
  name: Azure Interior
  city: Fremont
  country_id: United States (#233)
  email: vauxoo@yourcompany.example.com
  phone: +58 212 681 0538

  id: 16
  name: Lumber Inc
  city: Stockton
  country_id: United States (#233)
  email: lumber-inv92@example.com
  phone: (828)-316-0593
```

```text
> odoo_count(model='res.partner', domain='[["is_company", "=", true], ["country_id.code", "=", "US"]]')

8 res.partner records match.
```

```text
> odoo_group(model='sale.order', groupby='state', aggregates='amount_total:sum')

3 sale.order grouped by state records:

  state: draft
  __count: 4
  amount_total: 5470.0
  __domain: ['state', '=', 'draft']

  state: sale
  __count: 15
  amount_total: 17670.5
  __domain: ['state', '=', 'sale']

  state: sent
  __count: 1
  amount_total: 1740.0
  __domain: ['state', '=', 'sent']
```

```text
> odoo_group(model='sale.order', groupby='state,user_id', aggregates='amount_total:sum')

5 sale.order grouped by state, user_id records:

  state: draft
  user_id: Marc Demo (#5)
  __count: 2
  amount_total: 2145.0
  __domain: &, ['state', '=', 'draft'], ['user_id', '=', 5]

  state: draft
  user_id: Mitchell Admin (#2)
  __count: 2
  amount_total: 3325.0
  __domain: &, ['state', '=', 'draft'], ['user_id', '=', 2]

  state: sale
  user_id: Marc Demo (#5)
  __count: 11
  amount_total: 10027.0
  __domain: &, ['state', '=', 'sale'], ['user_id', '=', 5]

  state: sale
  user_id: Mitchell Admin (#2)
  __count: 4
  amount_total: 7643.5
  __domain: &, ['state', '=', 'sale'], ['user_id', '=', 2]

  state: sent
  user_id: Mitchell Admin (#2)
  __count: 1
  amount_total: 1740.0
  __domain: &, ['state', '=', 'sent'], ['user_id', '=', 2]
```

A malformed domain says what is wrong with it:

```text
> odoo_count(model='sale.order', domain='[["state", "=", "sale"')

Error: domain is not valid JSON (Expecting ',' delimiter). Example: [["state", "=", "sale"], ["amount_total", ">", 1000]]
```

With `ODOO_MCP_ALLOWED_MODELS=res.partner`, any other model is refused:

```text
> odoo_search(model='res.users', limit=1)

Error: model 'res.users' is not in the allow-list (res.partner)
```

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
matters: a refused call must cost nothing and reach nothing. The one exception is text
matched against a relation under an allow-list, where the server first reads the field
types of the allowed model.

## Licence

MIT.
