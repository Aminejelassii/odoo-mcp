# CLAUDE.md

Working notes for this repository. Read before changing code.

## What this is

An MCP server exposing read tools over an Odoo database via XML-RPC. The point of
the project is not the querying, which is thin. It is that a language model holding
these tools must not be able to damage an ERP. Changes that make the server more
capable at the cost of that property are the wrong trade.

## Commands

```bash
pip install -e ".[dev]"   # install with dev extras
pytest                    # whole suite, no Odoo instance needed, under a second
ruff check .              # lint
ruff format .             # format; CI runs --check, so format before committing
```

CI runs lint, format check and tests on Python 3.11, 3.12 and 3.13. All three must
pass.

## Layout

```
src/odoo_mcp/
  odoo_client.py   XML-RPC transport + the guardrails. The only module that talks
                   to Odoo, and the only place access is enforced.
  config.py        Reads the environment. The only module that touches os.environ.
  formatting.py    Odoo records -> text for a model. Pure functions, no I/O.
  server.py        Tool definitions. Argument parsing and error shaping.
```

Those boundaries are deliberate. If a change needs `os.environ` outside `config.py`
or a network call outside `odoo_client.py`, the design is being bent; push the need
back into the owning module instead.

## Invariants

These are the properties the tests exist to protect. Do not weaken them to make a
feature work.

1. **Read-only is the default.** `OdooConfig.read_only` defaults to `True` and only
   `ODOO_MCP_READ_ONLY=false` turns it off. An unparseable value is an error, never
   a silent `False`.
2. **`READ_METHODS` is an allow-list.** Any method not in it counts as a write. Never
   convert this to a deny-list of known write methods: a new ORM method must be
   refused by default, not permitted by oversight.
3. **`_check` runs before the connection.** A refused call must reach nothing and
   cost nothing. The tests assert this by calling `_check` on a client that was never
   connected. `_check_paths` follows the same rule. There is one exception:
   `_check_relation_values` needs field types to refuse `["user_ids", "=", "admin"]`,
   so with an allow-list set it may connect and call `fields_get` on the model already
   allowed. Nothing else may reach Odoo before a refusal.
4. **Results are capped.** `HARD_MAX_RECORDS` is a ceiling a caller cannot raise.
5. **Tool arguments are validated before `get_client()`.** Otherwise a malformed
   domain is reported as a connection or config error and the model fixes the wrong
   problem. There is a test for this; keep it passing.
6. **Tools return error strings, they do not raise.** `_guard` catches `OdooError`
   and `ConfigError` and returns `Error: ...`. Anything else still raises, because
   swallowing a real bug helps nobody.

## Conventions

**Errors are written for a model to act on.** Name what was wrong and show a correct
example. `domain is not valid JSON ... Example: [["state", "=", "sale"]]` is useful;
`invalid input` is not. `_clean_fault` exists for the same reason: Odoo wraps its
real message in a Python traceback, and only the last line carries meaning.

**Comments explain why, not what.** The code says what it does. A comment earns its
place by recording a decision or a trap, such as why `False` is treated as empty.

**Tests are named as sentences.** `test_unknown_methods_count_as_writes`, not
`test_check_2`. The name should say what breaks if the test fails. Group related
cases in classes.

**No network in tests.** The suite must stay runnable offline. Test the guardrails
by asserting they raise first; test formatting with literal dicts shaped like real
Odoo payloads.

## Traps

**The `mcp` SDK is 2.x.** The server class is `MCPServer`, imported from
`mcp.server.mcpserver`. The 1.x name `FastMCP` does not exist here. Model fields are
snake_case: `tool.input_schema`, `ToolAnnotations(read_only_hint=...)`. Code or docs
written against 1.x will not run.

**Odoo returns `False` for every empty field,** whatever its declared type. A real
boolean `False` and an empty char field are indistinguishable from the value alone.
`render_value` drops both, which is the right call for a reader and is worth
remembering before trying to "fix" it.

**A many2one arrives as `[id, display_name]`** and an x2many as a bare list of ids.
Both are lists, so order the checks carefully in `render_value`.

**`read_group` takes its arguments as kwargs,** not positionally like `search_read`.
Odoo 19 renamed the Python-side method to `_read_group` with a different signature,
but the XML-RPC surface still exposes `read_group`, which is what this server calls.

## Adding a tool

1. Write it in `server.py`, decorated with `@server.tool(description=..., annotations=READ_ONLY)`.
2. Parse and validate every argument before calling `get_client()`.
3. Wrap the body in `_guard`.
4. Give it a description that says when to reach for it, not just what it does. The
   description is the only thing a model reads before choosing.
5. Add it to the expected set in `tests/test_server.py::TestRegistration`, and to the
   table in the README.

If the tool writes, it does not get `READ_ONLY` annotations, and it must fail clearly
when the server is in its default read-only mode rather than appearing available.
