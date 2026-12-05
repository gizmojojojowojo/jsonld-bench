from jsonld_bench.extract import extract, model_input


def test_reference_markup_is_captured_but_hidden_from_model(fixture_docs):
    doc = fixture_docs["fx-ec-kettle"]
    assert doc["reference_jsonld"][0]["sku"] == "RG-KET-09"
    shown = model_input(doc)
    assert "gtin13" not in shown and "0812345678901" not in shown
    assert "application/ld+json" not in shown


def test_scripts_and_styles_are_dropped(fixture_docs):
    shown = model_input(fixture_docs["fx-ec-kettle"])
    assert "999" not in shown  # decoy price inside a <script>
    assert "font-weight" not in shown


def test_visible_text_title_canonical_and_images(fixture_docs):
    doc = fixture_docs["fx-ec-kettle"]
    assert doc["url"] == "https://ridgeline-goods.example/products/summit-pour-over-kettle"
    assert doc["title"].startswith("Summit Pour-Over Kettle")
    assert "$129.00" in doc["text"]
    assert doc["images"][0] == "https://ridgeline-goods.example/img/summit-kettle-black.jpg"
    assert "https://ridgeline-goods.example/img/summit-kettle-side.jpg" in doc["images"]


def test_lenient_json_ld_parsing():
    html = """<html><head><script type="application/ld+json">{"@type": "Product", "name": "X",}</script>
    </head><body><p>Hello world, this is a page.</p></body></html>"""
    doc = extract(html, "https://a.example/")
    assert doc["reference_jsonld"] == [{"@type": "Product", "name": "X"}]


def test_truncation_flag():
    html = "<html><body>" + "".join(f"<p>line number {i}</p>" for i in range(2000)) + "</body></html>"
    doc = extract(html, "https://a.example/", max_chars=500)
    assert doc["text_truncated"] and len(doc["text"]) <= 500
