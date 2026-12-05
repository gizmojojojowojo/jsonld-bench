from jsonld_bench.checks import vocab
from jsonld_bench.checks.validity import check_validity


def test_vocab_hierarchy():
    assert vocab.is_a("Plumber", "LocalBusiness")
    assert vocab.is_a("HVACBusiness", "LocalBusiness")
    assert vocab.is_a("ProductGroup", "Product")
    assert not vocab.is_type("PlumbingService")
    assert vocab.enum_type_of("https://schema.org/InStock") == "ItemAvailability"
    assert "telephone" in vocab.allowed_properties("Plumber")


def test_good_product():
    data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "X",
        "image": "https://a.example/x.jpg",
        "brand": {"@type": "Brand", "name": "B"},
        "offers": {"@type": "Offer", "price": "10.00", "priceCurrency": "USD"},
    }
    result = check_validity(data, "product")
    assert result.has_context and result.vocab_valid and result.category_match
    assert result.required_coverage == 1.0
    assert "brand" in result.recommended_present


def test_unknown_type_and_property_and_misplaced():
    data = {
        "@context": "https://schema.org",
        "@type": "PlumbingService",
        "name": "X",
        "phoneNumber": "1",
        "address": {"@type": "PostalAddress", "streetAddress": "1 Main", "price": "3"},
    }
    result = check_validity(data, "local_business")
    assert result.unknown_types == ["PlumbingService"]
    assert "PlumbingService.phoneNumber" in result.unknown_properties
    assert "PostalAddress.price" in result.misplaced_properties
    assert not result.category_match
    assert result.required_missing == ["name", "address"]


def test_graph_and_prefixed_types():
    data = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "WebPage", "name": "Home"},
            {"@type": "schema:Plumber", "name": "P", "address": {"@type": "PostalAddress", "addressLocality": "L"}},
        ],
    }
    result = check_validity(data, "local_business")
    assert result.category_match and result.main_type == "Plumber"
    assert result.required_coverage == 1.0


def test_aggregate_offer_counts_as_price():
    data = {
        "@type": "Product",
        "name": "X",
        "image": "i",
        "offers": {"@type": "AggregateOffer", "lowPrice": 5, "priceCurrency": "USD"},
    }
    assert check_validity(data, "product").required_coverage == 1.0
