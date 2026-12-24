"""Configuration, read from the environment.

The server is launched by an MCP client (Claude Desktop, an IDE, a script), which
passes environment variables rather than command-line flags. Everything the
server needs comes from here, and nothing else in the package reads os.environ.
"""

from __future__ import annotations

import os

from .odoo_client import OdooConfig

# Returning 2000 records to a language model is never useful: it blows the
# context window and the model reads the first few anyway. Callers can ask for
# less, never for more.
DEFAULT_MAX_RECORDS = 50
HARD_MAX_RECORDS = 200

TRUE_VALUES = {"1", "true", "yes", "on"}
FALSE_VALUES = {"0", "false", "no", "off"}


class ConfigError(RuntimeError):
    """Raised when the environment is missing or contradictory."""


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in TRUE_VALUES:
        return True
    if value in FALSE_VALUES:
        return False
    raise ConfigError(f"{name} must be true or false, got {raw!r}")


def _positive_int(name: str, default: int, maximum: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from exc
    if value < 1:
        raise ConfigError(f"{name} must be at least 1, got {value}")
    return min(value, maximum)


def _models(name: str) -> tuple[str, ...]:
    raw = os.environ.get(name, "")
    names = tuple(part.strip() for part in raw.split(",") if part.strip())
    return names


def load_odoo_config() -> OdooConfig:
    """Build an OdooConfig from the environment, or explain what is missing."""
    missing = [
        var
        for var in ("ODOO_URL", "ODOO_DB", "ODOO_USERNAME")
        if not os.environ.get(var, "").strip()
    ]
    if missing:
        raise ConfigError(
            "missing environment variables: "
            + ", ".join(missing)
            + ". See the README for an example configuration."
        )

    # An API key generated in Odoo (Preferences > Account Security) is preferred
    # over the account password, and goes in the same place.
    secret = os.environ.get("ODOO_API_KEY") or os.environ.get("ODOO_PASSWORD") or ""
    if not secret.strip():
        raise ConfigError("set either ODOO_API_KEY or ODOO_PASSWORD")

    return OdooConfig(
        url=os.environ["ODOO_URL"].strip(),
        db=os.environ["ODOO_DB"].strip(),
        username=os.environ["ODOO_USERNAME"].strip(),
        password=secret,
        read_only=_flag("ODOO_MCP_READ_ONLY", default=True),
        allowed_models=_models("ODOO_MCP_ALLOWED_MODELS"),
    )


def max_records() -> int:
    return _positive_int("ODOO_MCP_MAX_RECORDS", DEFAULT_MAX_RECORDS, HARD_MAX_RECORDS)
