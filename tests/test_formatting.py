"""Formatting tests, written around the Odoo quirks that cost tokens."""

from __future__ import annotations

from odoo_mcp.formatting import (
    render_fields,
    render_record,
    render_records,
    render_value,
    shorten,
    strip_html,
)


class TestRenderValue:
    def test_false_means_empty_and_is_dropped(self):
        """Odoo returns False for every empty field, whatever its type."""
        assert render_value(False) is None
        assert render_value("") is None
        assert render_value(None) is None

    def test_many2one_becomes_readable(self):
        assert render_value([7, "Deco Addict"]) == "Deco Addict (#7)"

    def test_short_id_list_is_kept_whole(self):
        assert render_value([1, 2, 3]) == "1, 2, 3"

    def test_long_id_list_is_summarised(self):
        rendered = render_value(list(range(40)))
        assert rendered.endswith("(40 in total)")
        assert rendered.count(",") == 10

    def test_empty_list_is_dropped(self):
        assert render_value([]) is None

    def test_html_is_stripped(self):
        assert render_value("<p>Hello <b>world</b></p>") == "Hello world"

    def test_plain_text_with_an_angle_bracket_survives(self):
        assert render_value("quantity > 10") == "quantity > 10"

    def test_true_is_printed(self):
        assert render_value(True) == "yes"


class TestShorten:
    def test_short_text_is_untouched(self):
        assert shorten("hello", 300) == "hello"

    def test_long_text_says_how_much_was_cut(self):
        rendered = shorten("word " * 200, 100)
        assert "more characters" in rendered
        assert len(rendered) < 160

    def test_the_cut_lands_on_a_word_boundary(self):
        rendered = shorten("alpha beta gamma delta epsilon", 20)
        assert rendered.split("...")[0].rstrip() in "alpha beta gamma delta epsilon"
        assert not rendered.split("...")[0].rstrip().endswith("delt")


class TestStripHtml:
    def test_whitespace_is_collapsed(self):
        assert strip_html("<div>\n  a\n\n  b\n</div>") == "a b"


class TestRenderRecord:
    def test_id_comes_first_whatever_the_dict_order(self):
        rendered = render_record({"name": "Acme", "id": 4})
        assert rendered.splitlines()[0].strip() == "id: 4"

    def test_empty_fields_do_not_appear(self):
        rendered = render_record({"id": 1, "name": "Acme", "ref": False})
        assert "ref" not in rendered

    def test_a_record_with_nothing_in_it_says_so(self):
        assert "empty" in render_record({"ref": False, "comment": ""})


class TestRenderGroup:
    """Groups as read_group returns them, internal keys included."""

    GROUP = {
        "state": "draft",
        "user_id": [5, "Marc Demo"],
        "__count": 2,
        "amount_total": 2145.0,
        "__domain": ["&", ["state", "=", "draft"], ["user_id", "=", 5]],
    }

    def test_the_domain_of_a_group_is_not_shown(self):
        assert "domain" not in render_record(self.GROUP)

    def test_the_count_of_a_group_loses_its_underscores(self):
        lines = render_record(self.GROUP).splitlines()
        assert "  count: 2" in lines
        assert "__count" not in render_record(self.GROUP)

    def test_any_other_internal_key_is_not_shown(self):
        group = {**self.GROUP, "__context": {"group_by": ["user_id"]}, "__made_up_key": "x"}
        assert render_record(group) == render_record(self.GROUP)

    def test_group_values_and_aggregates_are_left_alone(self):
        lines = render_record(self.GROUP).splitlines()
        assert "  state: draft" in lines
        assert "  user_id: Marc Demo (#5)" in lines
        assert "  amount_total: 2145.0" in lines


class TestRenderRecords:
    def test_no_match_is_stated_plainly(self):
        assert render_records("res.partner", []) == "No res.partner record matches."

    def test_a_truncated_result_set_says_how_many_were_held_back(self):
        records = [{"id": n} for n in range(5)]
        rendered = render_records("res.partner", records, total=120)
        assert "5 of 120" in rendered
        assert "narrow the domain" in rendered

    def test_a_complete_result_set_does_not_nag(self):
        records = [{"id": n} for n in range(3)]
        rendered = render_records("res.partner", records, total=3)
        assert "narrow the domain" not in rendered

    def test_singular_and_plural(self):
        assert "1 res.partner record:" in render_records("res.partner", [{"id": 1}], 1)
        assert "2 res.partner records:" in render_records("res.partner", [{"id": 1}, {"id": 2}], 2)


class TestRenderFields:
    def test_relations_point_at_their_target(self):
        rendered = render_fields(
            "res.partner",
            {
                "parent_id": {
                    "type": "many2one",
                    "string": "Related Company",
                    "relation": "res.partner",
                }
            },
        )
        assert "-> res.partner" in rendered
        assert "(many2one)" in rendered

    def test_selection_values_are_listed(self):
        rendered = render_fields(
            "sale.order",
            {
                "state": {
                    "type": "selection",
                    "string": "Status",
                    "selection": [["draft", "Quotation"], ["sale", "Sales Order"]],
                }
            },
        )
        assert "draft, sale" in rendered

    def test_a_label_that_merely_repeats_the_name_is_not_printed_twice(self):
        rendered = render_fields("res.partner", {"street": {"type": "char", "string": "Street"}})
        assert rendered.count("street") + rendered.count("Street") == 1

    def test_required_and_readonly_are_flagged(self):
        rendered = render_fields(
            "res.partner",
            {"name": {"type": "char", "string": "Name", "required": True, "readonly": True}},
        )
        assert "[required]" in rendered and "[readonly]" in rendered
