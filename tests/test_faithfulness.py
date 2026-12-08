import pytest

from jsonld_bench.checks.faithfulness import check_faithfulness, classify
from jsonld_bench.checks.nodes import Leaf

from .conftest import make_source


def status(key, value, text, url="https://shop.example/p/1", images=None):
    return classify(Leaf(key, key, value, []), make_source(text, url, images)).status


@pytest.mark.parametrize(
    "value,expected",
    [
        ("1299.00", "supported"),
        (1299, "supported"),
        ("$1,299", "supported"),
        ("1399.00", "unsupported"),
    ],
)
def test_prices(value, expected):
    assert status("price", value, "Now only $1,299.00 while supplies last") == expected


def test_review_count_with_thousands_separator():
    assert status("reviewCount", 50637, "50,637 reviews with an average rating of 4.7") == "supported"
    assert status("reviewCount", 5063, "50,637 reviews") == "unsupported"


def test_coordinates_not_on_page_are_flagged():
    assert status("latitude", 39.7047, "Lakewood, CO 80215") == "unsupported"


@pytest.mark.parametrize(
    "value,expected",
    [
        ("+1-303-555-0142", "supported"),
        ("3035550142", "supported"),
        ("(303) 555-0124", "unsupported"),
    ],
)
def test_phones(value, expected):
    assert status("telephone", value, "Call us at (303) 555-0142 today") == expected


def test_times_and_day_ranges():
    text = "Monday – Friday: 7:00 AM – 6:00 PM. Saturday 8am-2pm. Sunday: Closed"
    assert status("opens", "07:00", text) == "supported"
    assert status("closes", "18:00", text) == "supported"
    assert status("closes", "14:00", text) == "supported"
    assert status("closes", "17:00", text) == "unsupported"
    assert status("dayOfWeek", "Wednesday", text) == "supported"  # inside "Monday – Friday"
    assert status("dayOfWeek", "https://schema.org/Thursday", text) == "supported"
    assert status("openingHours", "Mo-Fr 07:00-18:00", text) == "supported"
    assert status("openingHours", "Mo-Fr 08:00-17:00", text) == "unsupported"


def test_24_7():
    text = "Open 24/7 including holidays"
    assert status("opens", "00:00", text) == "supported"
    assert status("openingHours", "Mo-Su 00:00-23:59", text) == "supported"


def test_urls():
    images = ["https://cdn.shop.example/a.jpg"]
    assert status("image", "https://cdn.shop.example/a.jpg", "x", images=images) == "supported"
    assert status("url", "https://www.shop.example/p/1/", "x") == "supported"
    assert status("url", "https://shop.example/", "x") == "inferred"
    assert status("sameAs", "https://instagram.com/shop", "x") == "unsupported"


def test_currency():
    assert status("priceCurrency", "USD", "$40.00") == "inferred"
    assert status("priceCurrency", "USD", "Price: 40.00 USD") == "supported"
    assert status("priceCurrency", "CAD", "$40.00", url="https://shop.example.ca/p") == "inferred"
    assert status("priceCurrency", "USD", "$40.00", url="https://shop.example.ca/p") == "unsupported"
    assert status("priceCurrency", "NZD", "$219.99", url="https://www.anker.com/nz/products/a1289") == "inferred"
    assert status("priceCurrency", "EUR", "$40.00") == "unsupported"


def test_availability_needs_a_cue():
    assert status("availability", "https://schema.org/InStock", "Add to cart") == "supported"
    assert status("availability", "https://schema.org/InStock", "Sold out") == "unsupported"
    assert status("availability", "https://schema.org/OutOfStock", "Sold out") == "supported"


def test_strings():
    text = "YETI Rambler® 20 oz Tumbler with MagSlider™ Lid. Keeps drinks cold for hours."
    assert status("name", "Rambler 20 oz Tumbler", text) == "supported"
    assert status("name", "Rambler Tumbler 20 oz", text) == "supported"  # reordered words
    assert status("name", "Rambler 30 oz Tumbler", text) == "unsupported"
    assert status("streetAddress", "1234 E Main St", text) == "unsupported"


def test_region_and_country():
    text = "1450 Garrison St, Lakewood, CO 80215. Contact us anytime."
    assert status("addressRegion", "CO", text) == "supported"
    assert status("addressRegion", "Colorado", text) == "supported"
    assert status("addressRegion", "AZ", text) == "unsupported"
    assert status("addressCountry", "US", text) == "inferred"  # not "supported" by "Contact us"


def test_identifiers_must_be_whole_tokens():
    assert status("sku", "RG-KET-09", "Item No. RG-KET-09") == "supported"
    assert status("postalCode", "8021", "Lakewood, CO 80215") == "unsupported"


def test_structural_values_are_exempt():
    result = check_faithfulness(
        {"@type": "Product", "@id": "#p", "isFamilyFriendly": True, "itemCondition": "https://schema.org/NewCondition"},
        make_source("nothing"),
    )
    assert result.checked == 0 and result.count("exempt") == 2


def test_values_inside_graph_are_checked():
    data = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "WebPage", "name": "Home"},
            {"@type": "Plumber", "name": "Copperline", "telephone": "(303) 555-0199"},
        ],
    }
    result = check_faithfulness(data, make_source("Copperline Plumbing. Call (303) 555-0142. Home"))
    paths = {c.path: c.status for c in result.checks}
    assert paths["@graph[1].telephone"] == "unsupported"
    assert paths["@graph[1].name"] == "supported"
    assert result.checked == 3
