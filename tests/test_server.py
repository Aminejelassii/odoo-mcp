"""Server-level tests: what the model sees when a call goes wrong.

A tool that raises hands the model a stack trace it cannot act on. A tool that
returns a sentence naming the mistake gets a corrected call on the next turn.
These tests are about that difference, so they assert on the wording as much as
on the behaviour.
"""

from __future__ import annotations

import asyncio

import pytest

from odoo_mcp import server as srv
from odoo_mcp.odoo_client import OdooClient, OdooConfig

ODOO_VARS = [
    "ODOO_URL",
    "ODOO_DB",
    "ODOO_USERNAME",
    "ODOO_PASSWORD",
    "ODOO_API_KEY",
    "ODOO_MCP_READ_ONLY",
    "ODOO_MCP_ALLOWED_MODELS",
    "ODOO_MCP_MAX_RECORDS",
]


@pytest.fixture(autouse=True)
def no_environment(monkeypatch):
    """No credentials and no cached client, so nothing can reach the network."""
    for name in ODOO_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(srv, "_client", None)
    yield
    monkeypatch.setattr(srv, "_client", None)


class TestRegistration:
    def test_every_tool_is_registered(self):
        names = {tool.name for tool in asyncio.run(srv.server.list_tools())}
        assert names == {
            "odoo_list_models",
            "odoo_inspect_model",
            "odoo_search",
            "odoo_count",
            "odoo_group",
        }

    def test_every_tool_declares_itself_read_only(self):
        """The hint is what lets a client show these as safe to run unattended."""
        for tool in asyncio.run(srv.server.list_tools()):
            assert tool.annotations is not None, tool.name
            assert tool.annotations.read_only_hint is True, tool.name
            assert tool.annotations.destructive_hint is False, tool.name

    def test_every_tool_has_a_description(self):
        for tool in asyncio.run(srv.server.list_tools()):
            assert tool.description and len(tool.description) > 40, tool.name


class TestDomainParsing:
    def test_broken_json_is_reported_as_broken_json(self):
        """Not as a connection error: the input is wrong, and saying which part
        is wrong is the whole value of the message."""
        result = srv.odoo_count("res.partner", "[[bad")
        assert "not valid JSON" in result
        assert "Example:" in result

    def test_a_non_list_domain_is_refused(self):
        assert "list of triples" in srv.odoo_count("res.partner", "42")

    def test_input_is_checked_before_the_connection_is_attempted(self):
        """With no credentials at all, a bad domain must still be reported as a
        bad domain. Otherwise the model fixes the wrong problem."""
        assert "not valid JSON" in srv.odoo_search("res.partner", domain="{oops")

    def test_an_empty_domain_is_legal(self):
        """It means 'everything', and only the missing config should complain."""
        assert "missing environment variables" in srv.odoo_count("res.partner", "")


class TestConfigErrors:
    def test_missing_credentials_are_named(self):
        result = srv.odoo_search("res.partner")
        assert "ODOO_URL" in result and "ODOO_DB" in result

    def test_the_error_is_returned_not_raised(self):
        assert srv.odoo_list_models().startswith("Error:")


class TestArgumentChecks:
    def test_group_without_a_groupby_says_so(self):
        assert "at least one field" in srv.odoo_group("res.partner", "")

    def test_whitespace_only_groupby_counts_as_empty(self):
        assert "at least one field" in srv.odoo_group("res.partner", "  ,  ")


class FakeModels:
    """Stands in for the XML-RPC proxy: canned replies, and a record of the calls."""

    def __init__(self, **replies):
        self.replies = replies
        self.calls = []

    def execute_kw(self, db, uid, password, model, method, args, kwargs):
        self.calls.append((model, method, args, kwargs))
        reply = self.replies[method]
        return reply[: kwargs["limit"]] if isinstance(reply, list) else reply


@pytest.fixture
def connect(monkeypatch):
    """Install a client that is already connected to the given fake."""

    def install(fake, allowed_models=()):
        config = OdooConfig("http://localhost", "d", "u", "p", allowed_models=allowed_models)
        client = OdooClient(config)
        client._uid, client._models = 2, fake
        monkeypatch.setattr(srv, "_client", client)
        return fake

    return install


class TestGroup:
    def test_every_groupby_field_is_used(self, connect):
        """Odoo groups by the first field only unless lazy is turned off."""
        fake = connect(FakeModels(read_group=[{"state": "sale", "__count": 1}]))
        srv.odoo_group("sale.order", "state,user_id")
        kwargs = fake.calls[0][3]
        assert kwargs["groupby"] == ["state", "user_id"]
        assert kwargs["lazy"] is False

    def test_held_back_groups_are_announced(self, connect, monkeypatch):
        monkeypatch.setenv("ODOO_MCP_MAX_RECORDS", "2")
        connect(FakeModels(read_group=[{"state": name} for name in ("a", "b", "c")]))
        result = srv.odoo_group("sale.order", "state")
        assert "Only the first 2 groups" in result
        assert "state: c" not in result

    def test_a_complete_result_announces_nothing(self, connect, monkeypatch):
        monkeypatch.setenv("ODOO_MCP_MAX_RECORDS", "2")
        connect(FakeModels(read_group=[{"state": name} for name in ("a", "b")]))
        assert "Only the first" not in srv.odoo_group("sale.order", "state")


class TestListModels:
    PARTNER = {"model": "res.partner", "name": "Contact"}

    def test_held_back_models_are_announced(self, connect):
        connect(FakeModels(search_read=[self.PARTNER], search_count=401))
        assert srv.odoo_list_models().startswith("1 of 401 models")

    def test_a_complete_list_announces_nothing(self, connect):
        connect(FakeModels(search_read=[self.PARTNER], search_count=1))
        assert srv.odoo_list_models().startswith("1 model:")

    def test_an_allow_list_without_ir_model_still_lists_its_models(self, connect):
        fake = connect(FakeModels(search_read=[self.PARTNER], search_count=1), ("res.partner",))
        assert "res.partner - Contact" in srv.odoo_list_models("res")
        for _, _, args, _ in fake.calls:
            assert ["model", "in", ["res.partner"]] in args[0]

    def test_ir_model_itself_stays_refused(self, connect):
        fake = connect(FakeModels(), ("res.partner",))
        assert "not in the allow-list" in srv.odoo_search("ir.model")
        assert fake.calls == []


class TestHelpers:
    def test_fields_are_split_and_trimmed(self):
        assert srv._parse_fields(" name , email ") == ["name", "email"]

    def test_no_fields_means_an_empty_list(self):
        assert srv._parse_fields("") == []
        assert srv._parse_fields(None) == []

    def test_a_valid_domain_round_trips(self):
        assert srv._parse_domain('[["id", ">", 0]]') == [["id", ">", 0]]

    def test_an_empty_domain_is_an_empty_list(self):
        assert srv._parse_domain("") == []
        assert srv._parse_domain("   ") == []
        assert srv._parse_domain(None) == []
