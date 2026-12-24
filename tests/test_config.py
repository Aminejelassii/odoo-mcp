"""Configuration tests. Each one sets its own environment and cleans up after."""

from __future__ import annotations

import pytest

from odoo_mcp.config import HARD_MAX_RECORDS, ConfigError, load_odoo_config, max_records

BASE_ENV = {
    "ODOO_URL": "https://example.odoo.com",
    "ODOO_DB": "demo",
    "ODOO_USERNAME": "someone@example.com",
    "ODOO_PASSWORD": "secret",
}


@pytest.fixture
def env(monkeypatch):
    """A clean environment holding only the variables this package reads."""
    for name in list(BASE_ENV) + [
        "ODOO_API_KEY",
        "ODOO_MCP_READ_ONLY",
        "ODOO_MCP_ALLOWED_MODELS",
        "ODOO_MCP_MAX_RECORDS",
    ]:
        monkeypatch.delenv(name, raising=False)
    for name, value in BASE_ENV.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


class TestLoading:
    def test_read_only_by_default(self, env):
        """The safe setting is the one you get without asking."""
        assert load_odoo_config().read_only is True

    def test_an_api_key_wins_over_a_password(self, env):
        env.setenv("ODOO_API_KEY", "key-123")
        assert load_odoo_config().password == "key-123"

    def test_a_missing_variable_is_named(self, env):
        env.delenv("ODOO_DB")
        with pytest.raises(ConfigError, match="ODOO_DB"):
            load_odoo_config()

    def test_all_missing_variables_are_named_at_once(self, env):
        env.delenv("ODOO_DB")
        env.delenv("ODOO_USERNAME")
        with pytest.raises(ConfigError) as caught:
            load_odoo_config()
        assert "ODOO_DB" in str(caught.value) and "ODOO_USERNAME" in str(caught.value)

    def test_a_blank_variable_counts_as_missing(self, env):
        env.setenv("ODOO_DB", "   ")
        with pytest.raises(ConfigError, match="ODOO_DB"):
            load_odoo_config()

    def test_no_secret_at_all_is_refused(self, env):
        env.delenv("ODOO_PASSWORD")
        with pytest.raises(ConfigError, match="ODOO_API_KEY"):
            load_odoo_config()


class TestFlags:
    @pytest.mark.parametrize("value", ["false", "FALSE", "0", "no", "off"])
    def test_read_only_can_be_turned_off(self, env, value):
        env.setenv("ODOO_MCP_READ_ONLY", value)
        assert load_odoo_config().read_only is False

    @pytest.mark.parametrize("value", ["true", "1", "YES", "on"])
    def test_read_only_can_be_stated_explicitly(self, env, value):
        env.setenv("ODOO_MCP_READ_ONLY", value)
        assert load_odoo_config().read_only is True

    def test_a_meaningless_flag_is_an_error_not_a_guess(self, env):
        """'maybe' must not quietly become False and open up writes."""
        env.setenv("ODOO_MCP_READ_ONLY", "maybe")
        with pytest.raises(ConfigError, match="true or false"):
            load_odoo_config()


class TestAllowList:
    def test_a_comma_separated_list_is_split_and_trimmed(self, env):
        env.setenv("ODOO_MCP_ALLOWED_MODELS", " res.partner , crm.lead ")
        assert load_odoo_config().allowed_models == ("res.partner", "crm.lead")

    def test_an_empty_list_means_no_restriction(self, env):
        env.setenv("ODOO_MCP_ALLOWED_MODELS", "")
        assert load_odoo_config().allowed_models == ()

    def test_stray_commas_are_ignored(self, env):
        env.setenv("ODOO_MCP_ALLOWED_MODELS", "res.partner,,")
        assert load_odoo_config().allowed_models == ("res.partner",)


class TestMaxRecords:
    def test_there_is_a_default(self, env):
        assert max_records() == 50

    def test_a_caller_can_ask_for_fewer(self, env):
        env.setenv("ODOO_MCP_MAX_RECORDS", "10")
        assert max_records() == 10

    def test_nobody_can_ask_for_more_than_the_ceiling(self, env):
        env.setenv("ODOO_MCP_MAX_RECORDS", "100000")
        assert max_records() == HARD_MAX_RECORDS

    def test_zero_is_refused(self, env):
        env.setenv("ODOO_MCP_MAX_RECORDS", "0")
        with pytest.raises(ConfigError, match="at least 1"):
            max_records()

    def test_nonsense_is_refused(self, env):
        env.setenv("ODOO_MCP_MAX_RECORDS", "lots")
        with pytest.raises(ConfigError, match="whole number"):
            max_records()
