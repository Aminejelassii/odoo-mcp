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
        self.connect()
        try:
            return self._models.execute_kw(
                self.config.db,
                self._uid,
                self.config.password,
                model,
                method,
                args or [],
                kwargs or {},
            )
        except xmlrpc.client.Fault as fault:
            raise OdooError(_clean_fault(fault)) from fault
        except Exception as exc:  # noqa: BLE001
            raise OdooError(str(exc)) from exc


def _clean_fault(fault: xmlrpc.client.Fault) -> str:
    """Odoo wraps the real message in a Python traceback. Keep the last line."""
    text = (fault.faultString or "").strip()
    if not text:
        return "Odoo returned an error with no message"
    last = text.splitlines()[-1].strip()
    return last or text
