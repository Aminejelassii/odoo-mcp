"""The guardrails are the part worth testing.

Everything else in this package is a thin wrapper around an XML-RPC call. These
checks are what stands between a language model and someone's production
database, so they are tested without a server: the client never connects,
because ``_check`` runs first and is expected to raise before it would.
"""

from __future__ import annotations

import pytest

from odoo_mcp.odoo_client import OdooClient, OdooConfig, OdooError, _clean_fault


def make_client(**overrides) -> OdooClient:
    settings = {
        "url": "https://example.odoo.com",
        "db": "demo",
        "username": "someone@example.com",
        "password": "secret",
    }
    settings.update(overrides)
    return OdooClient(OdooConfig(**settings))


class TestUrl:
    def test_trailing_slash_is_dropped(self):
        config = OdooConfig(url="https://example.odoo.com/", db="d", username="u", password="p")
        assert config.url == "https://example.odoo.com"

    def test_scheme_is_required(self):
        with pytest.raises(ValueError, match="http"):
            OdooConfig(url="example.odoo.com", db="d", username="u", password="p")


class TestReadOnly:
    def test_reads_pass(self):
        client = make_client(read_only=True)
        client._check("res.partner", "search_read")  # does not raise

    @pytest.mark.parametrize("method", ["write", "create", "unlink", "action_confirm"])
    def test_writes_are_refused(self, method):
        client = make_client(read_only=True)
        with pytest.raises(OdooError, match="read-only"):
            client._check("res.partner", method)

    def test_unknown_methods_count_as_writes(self):
        """An allow-list of reads, not a deny-list of writes: a method nobody
        anticipated must be refused rather than waved through."""
        client = make_client(read_only=True)
        with pytest.raises(OdooError):
            client._check("res.partner", "some_new_orm_method")

    def test_writes_pass_when_the_operator_opts_in(self):
        client = make_client(read_only=False)
        client._check("res.partner", "write")  # does not raise


class TestAllowList:
    def test_empty_allow_list_permits_every_model(self):
        client = make_client(allowed_models=())
        client._check("account.move", "read")  # does not raise

    def test_model_outside_the_list_is_refused(self):
        client = make_client(allowed_models=("res.partner",))
        with pytest.raises(OdooError, match="allow-list"):
            client._check("account.move", "read")

    def test_the_refusal_names_what_is_allowed(self):
        client = make_client(allowed_models=("res.partner", "crm.lead"))
        with pytest.raises(OdooError) as caught:
            client._check("account.move", "read")
        assert "crm.lead" in str(caught.value)
        assert "res.partner" in str(caught.value)

    def test_the_allow_list_applies_to_reads_too(self):
        client = make_client(allowed_models=("res.partner",), read_only=True)
        with pytest.raises(OdooError, match="allow-list"):
            client._check("ir.config_parameter", "search_read")


class TestFaultCleaning:
    def test_the_last_line_of_a_traceback_is_kept(self):
        import xmlrpc.client

        fault = xmlrpc.client.Fault(
            1,
            'Traceback (most recent call last):\n  File "x.py", line 1\n'
            "odoo.exceptions.AccessError: You are not allowed to access 'Partner'.",
        )
        assert _clean_fault(fault) == (
            "odoo.exceptions.AccessError: You are not allowed to access 'Partner'."
        )

    def test_an_empty_fault_still_says_something(self):
        import xmlrpc.client

        assert "no message" in _clean_fault(xmlrpc.client.Fault(1, ""))
