"""Thin XML-RPC client for Odoo.

Odoo exposes two XML-RPC endpoints: ``/xmlrpc/2/common`` for authentication and
``/xmlrpc/2/object`` for everything else. This module wraps them so the rest of
the package never has to think about transport, and so that every call goes
through one place where access rules can be enforced.
"""

from __future__ import annotations

import xmlrpc.client
from dataclasses import dataclass, field
from typing import Any


class OdooError(RuntimeError):
    """Raised when Odoo refuses a call or the connection fails."""


@dataclass
class OdooConfig:
    url: str
    db: str
    username: str
    password: str
    read_only: bool = True
    allowed_models: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        self.url = self.url.rstrip("/")
        if not self.url.startswith(("http://", "https://")):
            raise ValueError("url must start with http:// or https://")


# Methods that only read. Everything else counts as a write.
READ_METHODS = frozenset(
    {
        "search",
        "search_read",
        "search_count",
        "read",
        "fields_get",
        "read_group",
        "name_search",
        "default_get",
        "check_access_rights",
    }
)

RELATION_TYPES = frozenset({"many2one", "one2many", "many2many"})
DOMAIN_OPERATORS = frozenset({"&", "|", "!"})


@dataclass
class OdooClient:
    config: OdooConfig
    _uid: int | None = field(default=None, init=False, repr=False)
    _models: Any = field(default=None, init=False, repr=False)

    # ----------------------------------------------------------------- auth
    def connect(self) -> int:
        """Authenticate and cache the user id. Idempotent."""
        if self._uid is not None:
            return self._uid

        common = xmlrpc.client.ServerProxy(f"{self.config.url}/xmlrpc/2/common")
        try:
            uid = common.authenticate(
                self.config.db, self.config.username, self.config.password, {}
            )
        except Exception as exc:  # noqa: BLE001 - surfaced to the caller as OdooError
            raise OdooError(f"could not reach {self.config.url}: {exc}") from exc

        if not uid:
            raise OdooError("authentication failed: check database, user and password")

        self._uid = uid
        self._models = xmlrpc.client.ServerProxy(f"{self.config.url}/xmlrpc/2/object")
        return uid

    def version(self) -> dict[str, Any]:
        common = xmlrpc.client.ServerProxy(f"{self.config.url}/xmlrpc/2/common")
        try:
            return common.version()
        except Exception as exc:  # noqa: BLE001
            raise OdooError(f"could not reach {self.config.url}: {exc}") from exc

    # ------------------------------------------------------------ guardrails
    def _check(self, model: str, method: str) -> None:
        if self.config.allowed_models and model not in self.config.allowed_models:
            allowed = ", ".join(sorted(self.config.allowed_models))
            raise OdooError(f"model '{model}' is not in the allow-list ({allowed})")

        if self.config.read_only and method not in READ_METHODS:
            raise OdooError(
                f"'{method}' writes, and the server runs in read-only mode. "
                "Set ODOO_MCP_READ_ONLY=false to allow writes."
            )

    def _check_paths(self, args: list[Any], kwargs: dict[str, Any]) -> None:
        """Refuse field paths that leave the model the allow-list just approved.

        ``user_ids.login`` in a res.partner domain is evaluated by Odoo against
        res.users, so a count is enough to probe a model that was never allowed.
        Finding out where a path leads would take a call to Odoo, and a refusal
        must reach nothing, so with an allow-list every path is refused.
        """
        if not self.config.allowed_models:
            return

        # "any" takes a whole domain on the related model: a path without a dot.
        paths = [
            name
            for name, operator, _ in _call_conditions(args, kwargs)
            if "." in name or "any" in operator.lower()
        ]
        for name in ("fields", "groupby", "order", "orderby"):
            value = kwargs.get(name) or []
            names = [value] if isinstance(value, str) else value
            paths += [item for item in names if isinstance(item, str) and "." in item]

        if paths:
            raise OdooError(
                f"'{paths[0]}' reaches into a related model, which is refused while an "
                "allow-list is set. Filter on the relation itself, by id. Example: "
                '[["country_id", "=", 233]]'
            )

    def _check_relation_values(self, model: str, args: list[Any], kwargs: dict[str, Any]) -> None:
        """Refuse text compared to a relation, which searches the related model.

        Odoo resolves ``["user_ids", "=", "admin"]`` with a name search on
        res.users, and that one matches logins. Only the field type tells it from
        a harmless text filter, so this check, unlike the others, asks Odoo first:
        it reads the schema of the model already allowed, and nothing else.
        """
        if not self.config.allowed_models:
            return

        names = {
            name for name, _, value in _call_conditions(args, kwargs) if not _is_only_ids(value)
        }
        if not names:
            return

        schema = self._call(model, "fields_get", [sorted(names)], {"attributes": ["type"]})
        for name in sorted(names):
            if schema.get(name, {}).get("type") in RELATION_TYPES:
                raise OdooError(
                    f"'{name}' is a relation, and matching it by text searches the related "
                    "model, which is refused while an allow-list is set. Use numeric ids. "
                    f'Example: [["{name}", "in", [7]]]'
                )

    # ----------------------------------------------------------------- calls
    def execute(
        self,
        model: str,
        method: str,
        args: list[Any] | None = None,
        kwargs: dict[str, Any] | None = None,
    ) -> Any:
        """Call ``method`` on ``model``, after the allow-list and read-only checks."""
        self._check(model, method)
        self._check_paths(args or [], kwargs or {})
        self.connect()
        self._check_relation_values(model, args or [], kwargs or {})
        return self._call(model, method, args or [], kwargs or {})

    def list_models(self, contains: str, limit: int) -> tuple[list[dict[str, Any]], int]:
        """The models this server may query, and how many there are in total.

        Discovery has to work with an allow-list that leaves ``ir.model`` out, so
        this reads it without ``_check``. The domain is built here and pinned to
        the allowed names, so it reveals nothing the operator did not list.
        """
        domain: list[Any] = [["model", "like", contains]] if contains else []
        if self.config.allowed_models:
            domain.append(["model", "in", sorted(self.config.allowed_models)])

        self.connect()
        options = {"fields": ["model", "name"], "limit": limit, "order": "model"}
        records = self._call("ir.model", "search_read", [domain], options)
        total = self._call("ir.model", "search_count", [domain], {})
        return records, total

    def _call(self, model: str, method: str, args: list[Any], kwargs: dict[str, Any]) -> Any:
        """The bare XML-RPC call. Callers must enforce the guardrails first."""
        try:
            return self._models.execute_kw(
                self.config.db,
                self._uid,
                self.config.password,
                model,
                method,
                args,
                kwargs,
            )
        except xmlrpc.client.Fault as fault:
            raise OdooError(_clean_fault(fault)) from fault
        except Exception as exc:  # noqa: BLE001
            raise OdooError(str(exc)) from exc


def _call_conditions(args: list[Any], kwargs: dict[str, Any]) -> list[tuple[str, str, Any]]:
    """Every domain condition in a call, wherever the domain was passed."""
    return _conditions([*args, kwargs.get("domain"), kwargs.get("args")])


def _conditions(node: Any) -> list[tuple[str, str, Any]]:
    if not isinstance(node, (list, tuple)):
        return []
    # ["!", "!", [...]] also has three items and starts with two strings.
    is_condition = len(node) == 3 and isinstance(node[0], str) and isinstance(node[1], str)
    if is_condition and node[0] not in DOMAIN_OPERATORS:
        # Stop here: the value is data. An email address has a dot and is not a path.
        return [(node[0], node[1], node[2])]
    return [condition for item in node for condition in _conditions(item)]


def _is_only_ids(value: Any) -> bool:
    """True for ids and for the False or None that means 'not set'."""
    if isinstance(value, (list, tuple)):
        return all(_is_only_ids(item) for item in value)
    return value is None or isinstance(value, int)


def _clean_fault(fault: xmlrpc.client.Fault) -> str:
    """Odoo wraps the real message in a Python traceback. Keep the last line."""
    text = (fault.faultString or "").strip()
    if not text:
        return "Odoo returned an error with no message"
    last = text.splitlines()[-1].strip()
    return last or text
