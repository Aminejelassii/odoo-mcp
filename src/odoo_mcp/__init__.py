"""A read-only MCP server for Odoo."""

from .odoo_client import OdooClient, OdooConfig, OdooError

__all__ = ["OdooClient", "OdooConfig", "OdooError", "__version__"]
__version__ = "0.1.0"
