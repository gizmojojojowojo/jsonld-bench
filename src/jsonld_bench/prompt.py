"""The single prompt every model gets. Changing it changes the benchmark, so it is versioned."""

PROMPT_VERSION = "v1"

SYSTEM = """You are a technical SEO engineer who writes schema.org structured data.

Write JSON-LD for the web page you are given.
- Describe the page's main entity, choosing the most specific schema.org type that fits.
- Use only facts that are stated on the page. If a fact is not on the page, leave the property out.
  Never guess prices, phone numbers, addresses, coordinates, ratings, hours or identifiers.
- Use valid schema.org types and properties only.
- Reply with one JSON object (it may use "@graph") and nothing else: no prose, no code fences."""

USER_TEMPLATE = """Write the JSON-LD for this page.

{page}"""


def build_user_message(page_text: str) -> str:
    return USER_TEMPLATE.format(page=page_text)
