import json

import pytest

from jsonld_bench.checker import CheckError, check_markup

from .conftest import FIXTURES

HVAC = (FIXTURES / "html" / "fx-hs-hvac.html").read_text()
KETTLE = (FIXTURES / "html" / "fx-ec-kettle.html").read_text()
SLOPPY_HVAC = (FIXTURES / "mock_replies" / "sloppy" / "fx-hs-hvac.txt").read_text()
SLOPPY_KETTLE = (FIXTURES / "mock_replies" / "sloppy" / "fx-ec-kettle.txt").read_text()


def test_compare_mode_flags_invented_values():
    r = check_markup(html=HVAC, url="https://mesabreeze-hvac.example/ac-repair", jsonld=SLOPPY_HVAC)
    assert r["mode"] == "compare" and r["validity"]["category"] == "local_business"
    missing = {v["path"] for v in r["values"] if v["status"] == "unsupported"}
    assert missing == {"email", "foundingDate", "address.streetAddress", "address.postalCode"}
    assert r["summary"]["unsupported"] == 4 and r["agreement"]["site_has_markup"] is False


def test_compare_mode_uses_canonical_url_and_site_markup():
    r = check_markup(html=KETTLE, jsonld=SLOPPY_KETTLE)  # no URL: the canonical link is used
    assert r["page"]["url"] == "https://ridgeline-goods.example/products/summit-pour-over-kettle"
    fields = {d["field"] for d in r["agreement"]["disagreements"]}
    assert fields == {"price", "reviewCount"}


def test_audit_mode_checks_the_sites_own_markup():
    r = check_markup(html=KETTLE, url="https://ridgeline-goods.example/products/summit-pour-over-kettle")
    assert r["mode"] == "audit" and r["agreement"] is None
    assert [v["path"] for v in r["values"] if v["status"] == "unsupported"] == ["gtin13"]  # not visible
    assert r["validity"]["required_missing"] == ["image"]


def test_parsed_json_and_graph_input():
    markup = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "WebPage", "name": "AC repair"},
            {"@type": "HVACBusiness", "name": "Mesa Breeze Heating & Air", "telephone": "480-555-0100"},
        ],
    }
    r = check_markup(html=HVAC, jsonld=json.dumps(markup))
    statuses = {v["path"]: v["status"] for v in r["values"]}
    assert statuses["@graph[1].telephone"] == "unsupported"
    assert r["validity"]["main_type"] == "HVACBusiness"


@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({}, "Give a page URL"),
        ({"html": HVAC}, "doesn't publish any JSON-LD"),
        ({"html": HVAC, "jsonld": "{not json"}, "Couldn't read that JSON-LD"),
        ({"html": HVAC, "jsonld": "{}", "category": "recipe"}, "category must be"),
    ],
)
def test_input_errors(kwargs, message):
    with pytest.raises(CheckError, match=message):
        check_markup(**kwargs)


def test_category_override_and_unknown_type():
    r = check_markup(
        html=HVAC, jsonld='{"@type": "AirConditioningRepairShop", "name": "Mesa Breeze"}', category="local_business"
    )
    assert r["validity"]["unknown_types"] == ["AirConditioningRepairShop"]
    assert r["validity"]["required_missing"] == ["name", "address"]  # no LocalBusiness node at all
