from jsonld_bench.parse import parse_reply


def test_bare_json_is_clean():
    result = parse_reply('{"@type": "Product", "name": "X"}')
    assert result.clean and result.data["name"] == "X"


def test_code_fence_with_prose():
    reply = 'Sure! Here you go:\n```json\n{"@type": "Product", "name": "X"}\n```\nAnything else?'
    result = parse_reply(reply)
    assert not result.clean and result.data["@type"] == "Product"


def test_script_tag_wrapper():
    reply = '<script type="application/ld+json">{"@type": "Plumber"}</script>'
    assert parse_reply(reply).data == {"@type": "Plumber"}


def test_braces_inside_strings_do_not_break_extraction():
    reply = 'Output: {"@type": "Product", "description": "Use {curly} braces"} done'
    assert parse_reply(reply).data["description"] == "Use {curly} braces"


def test_top_level_list_becomes_graph():
    assert parse_reply('[{"@type": "Product"}]').data == {"@graph": [{"@type": "Product"}]}


def test_garbage():
    result = parse_reply("I cannot help with that.")
    assert result.data is None and result.error
