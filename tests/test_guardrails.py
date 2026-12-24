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


class TestAllowListPaths:
    """A path such as ``user_ids.login`` queries res.users from res.partner."""

    @pytest.fixture(autouse=True)
    def no_connection(self, monkeypatch):
        """These go through ``execute``, so a regression would reach the network."""
        monkeypatch.setattr(OdooClient, "connect", lambda self: pytest.fail("tried to connect"))

    @pytest.mark.parametrize(
        "domain",
        [
            [["user_ids.login", "=", "admin"]],
            ["|", ["name", "=", "x"], ["user_ids.login", "=", "admin"]],
            ["!", "!", ["user_ids.login", "=", "admin"]],
            [["user_ids", "any", [["login", "=", "admin"]]]],
            [["user_ids", "NOT ANY", [["login", "=", "admin"]]]],
        ],
    )
    def test_a_domain_cannot_reach_a_model_outside_the_list(self, domain):
        client = make_client(allowed_models=("res.partner",))
        with pytest.raises(OdooError, match="related model"):
            client.execute("res.partner", "search_count", [domain])
        with pytest.raises(OdooError, match="related model"):
            client.execute("res.partner", "read_group", [], {"domain": domain})

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"fields": ["user_id.login"]},
            {"groupby": ["user_id.login"]},
            {"order": "user_id.login desc"},
        ],
    )
    def test_other_arguments_cannot_reach_it_either(self, kwargs):
        client = make_client(allowed_models=("res.partner",))
        with pytest.raises(OdooError, match="related model"):
            client.execute("res.partner", "search_read", [[]], kwargs)

    def test_dots_in_values_are_not_paths(self):
        client = make_client(allowed_models=("res.partner",))
        domain = [["email", "in", ["a@example.com", "b@example.com", "c@example.com"]]]
        client._check_paths([domain], {"fields": ["name"], "order": "name"})  # does not raise

    def test_paths_are_legal_without_an_allow_list(self):
        make_client()._check_paths([[["country_id.code", "=", "US"]]], {})  # does not raise


class FakeModels:
    """Stands in for the XML-RPC proxy and records which methods reach Odoo."""

    TYPES = {"name": "char", "user_ids": "one2many", "user_id": "many2one"}

    def __init__(self):
        self.methods = []

    def execute_kw(self, db, uid, password, model, method, args, kwargs):
        self.methods.append(method)
        if method == "fields_get":
            return {name: {"type": self.TYPES[name]} for name in args[0] if name in self.TYPES}
        return 1


class TestAllowListRelationValues:
    """``["user_ids", "=", "admin"]`` makes Odoo search res.users by login."""

    @pytest.fixture
    def odoo(self, monkeypatch):
        fake = FakeModels()
        monkeypatch.setattr(OdooClient, "connect", lambda self: setattr(self, "_models", fake))
        return fake

    @pytest.mark.parametrize(
        "condition",
        [
            ["user_ids", "=", "admin"],
            ["user_ids", "ilike", "adm"],
            ["user_id", "in", ["admin", "demo"]],
            ["user_id", "in", [2, "admin"]],
        ],
    )
    def test_a_relation_cannot_be_matched_by_text(self, odoo, condition):
        client = make_client(allowed_models=("res.partner",))
        domain = ["|", ["name", "=", "x"], condition]
        with pytest.raises(OdooError, match="numeric ids"):
            client.execute("res.partner", "search_count", [domain])
        with pytest.raises(OdooError, match="numeric ids"):
            client.execute("res.partner", "read_group", [], {"domain": domain})
        assert set(odoo.methods) == {"fields_get"}

    @pytest.mark.parametrize("value", [2, [2, 3], False, None])
    def test_ids_pass_without_a_schema_lookup(self, odoo, value):
        client = make_client(allowed_models=("res.partner",))
        client.execute("res.partner", "search_count", [[["user_id", "=", value]]])
        assert odoo.methods == ["search_count"]

    def test_text_fields_still_accept_text(self, odoo):
        client = make_client(allowed_models=("res.partner",))
        client.execute("res.partner", "search_count", [[["name", "ilike", "acme"]]])
        assert odoo.methods == ["fields_get", "search_count"]

    def test_relations_match_by_text_without_an_allow_list(self, odoo):
        make_client().execute("res.partner", "search_count", [[["user_ids", "=", "admin"]]])
        assert odoo.methods == ["search_count"]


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
