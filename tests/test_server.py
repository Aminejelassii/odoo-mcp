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
