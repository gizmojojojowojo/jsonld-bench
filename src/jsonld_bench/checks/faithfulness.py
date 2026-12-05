"""Faithfulness: can every value in the markup be traced back to the page the model saw?

Each leaf value gets one status:

* ``supported``   - found on the page (allowing for formatting: "$1,299.00" == 1299)
* ``inferred``    - not literally on the page but a safe derivation (USD from "$" on a US
                    site, bestRating 5 for "4.7 out of 5", the site's own homepage URL)
* ``unsupported`` - not on the page: a hallucination candidate
* ``exempt``      - structural values that need no evidence (booleans, most enumerations)

The hallucination rate is unsupported / (supported + inferred + unsupported).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from . import vocab
from .nodes import Leaf, iter_leaves

URL_KEYS = {"url", "image", "logo", "sameAs", "contentUrl", "thumbnailUrl", "hasMap", "photo", "mainEntityOfPage"}
NUMBER_KEYS = {
    "price",
    "lowPrice",
    "highPrice",
    "ratingValue",
    "reviewCount",
    "ratingCount",
    "offerCount",
    "minPrice",
    "maxPrice",
    "value",
    "width",
    "height",
    "weight",
    "depth",
    "latitude",
    "longitude",
}
PHONE_KEYS = {"telephone", "faxNumber"}
TIME_KEYS = {"opens", "closes"}
SCALE_KEYS = {"bestRating", "worstRating"}
DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DAY_ABBR = {"mo": 0, "tu": 1, "we": 2, "th": 3, "fr": 4, "sa": 5, "su": 6}
CURRENCY_SYMBOLS = {"$": {"USD", "CAD", "AUD", "NZD"}, "€": {"EUR"}, "£": {"GBP"}, "¥": {"JPY", "CNY"}}
TLD_CURRENCY = {".ca": "CAD", ".com.au": "AUD", ".au": "AUD", ".co.nz": "NZD", ".nz": "NZD", ".co.uk": "GBP"}
PATH_CURRENCY = {"/ca/": "CAD", "/en-ca/": "CAD", "/au/": "AUD", "/en-au/": "AUD", "/nz/": "NZD", "/uk/": "GBP"}
US_STATES = {
    "AL": "alabama",
    "AK": "alaska",
    "AZ": "arizona",
    "AR": "arkansas",
    "CA": "california",
    "CO": "colorado",
    "CT": "connecticut",
    "DE": "delaware",
    "FL": "florida",
    "GA": "georgia",
    "HI": "hawaii",
    "ID": "idaho",
    "IL": "illinois",
    "IN": "indiana",
    "IA": "iowa",
    "KS": "kansas",
    "KY": "kentucky",
    "LA": "louisiana",
    "ME": "maine",
    "MD": "maryland",
    "MA": "massachusetts",
    "MI": "michigan",
    "MN": "minnesota",
    "MS": "mississippi",
    "MO": "missouri",
    "MT": "montana",
    "NE": "nebraska",
    "NV": "nevada",
    "NH": "new hampshire",
    "NJ": "new jersey",
    "NM": "new mexico",
    "NY": "new york",
    "NC": "north carolina",
    "ND": "north dakota",
    "OH": "ohio",
    "OK": "oklahoma",
    "OR": "oregon",
    "PA": "pennsylvania",
    "RI": "rhode island",
    "SC": "south carolina",
    "SD": "south dakota",
    "TN": "tennessee",
    "TX": "texas",
    "UT": "utah",
    "VT": "vermont",
    "VA": "virginia",
    "WA": "washington",
    "WV": "west virginia",
    "WI": "wisconsin",
    "WY": "wyoming",
    "DC": "district of columbia",
}
IN_STOCK_CUES = ("add to cart", "add to bag", "add to basket", "in stock", "buy now", "ships within", "pick up today")
OUT_OF_STOCK_CUES = ("out of stock", "sold out", "notify me when", "currently unavailable", "not available")
NUMBER_RE = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
PHONE_RE = re.compile(r"(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}")
TIME_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?", re.I)
STRING_TOKEN_RE = re.compile(r"[a-z0-9]+")


DAY_RANGE_RE = re.compile(
    r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?\s*(?:-|–|—|to|through|thru)\s*(mon|tue|wed|thu|fri|sat|sun)[a-z]*\b"
)


def _days_on_page(lower: str) -> set[int]:
    """Day indexes (0=Monday) named on the page, with ranges like 'Monday – Friday' expanded."""
    days = {i for i, name in enumerate(DAY_NAMES) if re.search(rf"\b({name}|{name[:3]})\b", lower)}
    starts = [name[:3] for name in DAY_NAMES]
    for first, last in DAY_RANGE_RE.findall(lower):
        i, j = starts.index(first), starts.index(last)
        span = range(i, j + 1) if i <= j else [*range(i, 7), *range(0, j + 1)]
        days.update(span)
    return days


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.replace("®", " ").replace("™", " ").replace("©", " ").replace("&", " and ")
    return " ".join(STRING_TOKEN_RE.findall(value.lower()))


def _norm_url(url: str) -> str:
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    return f"{host}{parts.path.rstrip('/')}"


@dataclass
class SourceIndex:
    """Everything a value can be matched against, computed once per page."""

    raw: str
    norm: str
    tokens: set[str]
    numbers: set[float]
    phones: set[str]
    urls: set[str]
    site_roots: set[str]
    page_host: str
    page_path: str
    lower: str = field(repr=False, default="")
    days: set[int] = field(default_factory=set)

    @classmethod
    def build(cls, source_text: str, page_url: str, image_urls: list[str]) -> SourceIndex:
        norm = normalize_text(source_text)
        numbers = {float(n.replace(",", "")) for n in NUMBER_RE.findall(source_text)}
        phones = {re.sub(r"\D", "", p)[-10:] for p in PHONE_RE.findall(source_text)}
        parts = urlsplit(page_url)
        host = parts.netloc.lower()
        urls = {_norm_url(u) for u in [page_url, *image_urls]}
        roots = {_norm_url(f"https://{host}/")}
        lower = source_text.lower()
        return cls(
            source_text,
            norm,
            set(norm.split()),
            numbers,
            phones,
            urls,
            roots,
            host,
            parts.path.lower() + "/",
            lower,
            _days_on_page(lower),
        )


@dataclass
class LeafCheck:
    path: str
    key: str
    value: object
    kind: str
    status: str
    note: str = ""


@dataclass
class FaithfulnessResult:
    checks: list[LeafCheck]

    def count(self, status: str) -> int:
        return sum(1 for c in self.checks if c.status == status)

    @property
    def checked(self) -> int:
        return self.count("supported") + self.count("inferred") + self.count("unsupported")

    @property
    def hallucination_rate(self) -> float:
        return self.count("unsupported") / self.checked if self.checked else 0.0

    @property
    def unsupported(self) -> list[LeafCheck]:
        return [c for c in self.checks if c.status == "unsupported"]


def _as_number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = re.sub(r"[^\d.,-]", "", value).replace(",", "")
        try:
            return float(cleaned) if cleaned and re.search(r"\d", cleaned) else None
        except ValueError:
            return None
    return None


def _number_supported(num: float, src: SourceIndex) -> bool:
    return any(abs(num - n) < 0.005 for n in src.numbers)


def _time_variants(hour: int, minute: int) -> list[str]:
    h12 = hour % 12 or 12
    ampm = "am" if hour < 12 else "pm"
    variants = [
        f"{hour:02d}:{minute:02d}",
        f"{hour}:{minute:02d}",
        f"{h12}:{minute:02d} {ampm}",
        f"{h12}:{minute:02d}{ampm}",
    ]
    if minute == 0:
        variants += [f"{h12} {ampm}", f"{h12}{ampm}"]
    return variants


def _time_in_source(hour: int, minute: int, src: SourceIndex) -> bool:
    text = re.sub(r"\.", "", src.lower)  # "a.m." -> "am"
    for variant in _time_variants(hour, minute):
        if re.search(rf"(?<![\d:]){re.escape(variant)}(?![\d:])", text):
            return True
    # "7:00 - 6:00" style ranges without am/pm: accept the 12-hour digits.
    h12 = hour % 12 or 12
    return bool(re.search(rf"(?<![\d:]){h12}:{minute:02d}(?![\d:])", text))


def _is_24_7(src: SourceIndex) -> bool:
    return any(cue in src.lower for cue in ("24/7", "24 hours", "24-hour", "open 24", "around the clock"))


def _check_time(value: str, src: SourceIndex) -> tuple[str, str]:
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})(?::\d{2})?\s*", value)
    if not match:
        return "unsupported", "unparseable time"
    hour, minute = int(match.group(1)), int(match.group(2))
    if (hour, minute) in {(0, 0), (23, 59), (24, 0)} and _is_24_7(src):
        return "supported", "24/7 on page"
    return ("supported", "") if _time_in_source(hour, minute, src) else ("unsupported", "time not on page")


def _day_on_page(day_index: int, src: SourceIndex) -> bool:
    return day_index in src.days


def _check_day(value: str, src: SourceIndex) -> tuple[str, str]:
    label = vocab.strip_prefix(value).lower()
    for i, name in enumerate(DAY_NAMES):
        if label in (name, name[:2], name[:3]):
            if _day_on_page(i, src) or _is_24_7(src) or "7 days" in src.lower:
                return "supported", ""
            return "unsupported", "day not on page"
    return "unsupported", "not a day name"


def _check_opening_hours(value: str, src: SourceIndex) -> tuple[str, str]:
    """Strings like 'Mo-Fr 08:00-17:00'."""
    if value.strip().lower() in ("mo-su 00:00-23:59", "mo-su 00:00-24:00") and _is_24_7(src):
        return "supported", "24/7 on page"
    for t in re.findall(r"\d{1,2}:\d{2}", value):
        status, _ = _check_time(t, src)
        if status != "supported":
            return "unsupported", f"time {t} not on page"
    for abbr in re.findall(r"\b(Mo|Tu|We|Th|Fr|Sa|Su)\b", value):
        if not _day_on_page(DAY_ABBR[abbr.lower()], src) and not _is_24_7(src):
            return "unsupported", f"day {abbr} not on page"
    return "supported", ""


def _check_url(value: str, src: SourceIndex) -> tuple[str, str]:
    if vocab.enum_type_of(value):
        return "exempt", "schema.org enumeration"
    norm = _norm_url(value)
    if norm in src.urls:
        return "supported", ""
    if norm in src.site_roots:
        return "inferred", "site homepage"
    if not value.startswith("http"):
        return "unsupported", "not a URL"
    return "unsupported", "URL not shown on page"


def _guess_currency(src: SourceIndex) -> str | None:
    """Non-US storefronts that also use "$" (anker.com/nz/, sportinglife.ca, allbirds.com.au)."""
    for tld, code in TLD_CURRENCY.items():
        if src.page_host.endswith(tld):
            return code
    for segment, code in PATH_CURRENCY.items():
        if src.page_path.startswith(segment):
            return code
    return None


def _check_currency(value: str, src: SourceIndex) -> tuple[str, str]:
    code = value.strip().upper()
    if re.search(rf"\b{code}\b", src.raw):
        return "supported", ""
    symbols = [s for s, codes in CURRENCY_SYMBOLS.items() if code in codes]
    if not symbols or not any(s in src.raw for s in symbols):
        return "unsupported", "currency symbol not on page"
    locale = _guess_currency(src)
    if locale and locale != code:
        return "unsupported", f"page looks like {locale}"
    if code == "USD" or locale == code:
        return "inferred", "from currency symbol"
    return "unsupported", "ambiguous $ currency"


def _check_availability(value: str, src: SourceIndex) -> tuple[str, str]:
    label = vocab.strip_prefix(value)
    cues_in = any(c in src.lower for c in IN_STOCK_CUES)
    cues_out = any(c in src.lower for c in OUT_OF_STOCK_CUES)
    if label in ("InStock", "OnlineOnly", "InStoreOnly", "LimitedAvailability"):
        return ("supported", "") if cues_in else ("unsupported", "no in-stock cue on page")
    if label in ("OutOfStock", "SoldOut", "Discontinued"):
        return ("supported", "") if cues_out else ("unsupported", "no out-of-stock cue on page")
    return "exempt", "other availability value"


def _check_region(value: str, src: SourceIndex) -> tuple[str, str]:
    v = value.strip()
    if v.upper() in US_STATES:
        names = [v.upper(), US_STATES[v.upper()]]
    else:
        abbr = next((a for a, n in US_STATES.items() if n == v.lower()), None)
        names = [v] + ([abbr] if abbr else [])
    for name in names:
        pattern = rf"\b{re.escape(name)}\b"
        if re.search(pattern, src.raw if len(name) == 2 else src.lower, 0 if len(name) == 2 else re.I):
            return "supported", ""
    return "unsupported", "region not on page"


def _check_country(value: str, src: SourceIndex) -> tuple[str, str]:
    v = value.strip()
    # Two-letter codes are too ambiguous to match literally ("Contact US"), so they go through
    # the inference rules below; names and 3-letter codes must appear as whole words.
    if len(v) > 2 and (re.search(rf"\b{re.escape(v)}\b", src.raw) or f" {normalize_text(v)} " in f" {src.norm} "):
        return "supported", ""
    if v.upper() in ("US", "USA", "UNITED STATES"):
        if any(re.search(rf"\b{a}\b \d{{5}}", src.raw) for a in US_STATES) or ".com" in src.page_host:
            return "inferred", "US address/site"
    if v.upper() in ("CA", "CAN", "CANADA") and src.page_host.endswith(".ca"):
        return "inferred", "Canadian site"
    return "unsupported", "country not on page"


def _check_string(value: str, src: SourceIndex) -> tuple[str, str]:
    norm = normalize_text(value)
    if not norm:
        return "exempt", "no letters or digits"
    tokens = norm.split()
    if f" {norm} " in f" {src.norm} ":
        return "supported", ""
    coverage = sum(1 for t in tokens if t in src.tokens) / len(tokens)
    if len(tokens) >= 9:  # descriptions: tolerate light paraphrase
        return (
            ("supported", f"{coverage:.0%} of words on page")
            if coverage >= 0.75
            else ("unsupported", f"only {coverage:.0%} of words on page")
        )
    if len(tokens) >= 3 and coverage >= 0.9:
        return "supported", "words on page, reordered"
    return "unsupported", "text not on page"


def classify(leaf: Leaf, src: SourceIndex) -> LeafCheck:
    key, value = vocab.strip_prefix(leaf.key), leaf.value

    def result(kind: str, outcome: tuple[str, str]) -> LeafCheck:
        return LeafCheck(leaf.path, key, value, kind, outcome[0], outcome[1])

    if isinstance(value, bool):
        return result("boolean", ("exempt", ""))
    if key == "availability" and isinstance(value, str):
        return result("availability", _check_availability(value, src))
    if key == "dayOfWeek":  # before the enumeration rule: days are DayOfWeek members
        return result("day", _check_day(str(value), src))
    if isinstance(value, str) and vocab.enum_type_of(value):
        return result("enumeration", ("exempt", vocab.enum_type_of(value) or ""))
    if key in SCALE_KEYS:
        num = _as_number(value)
        if num is not None and (_number_supported(num, src) or num in (0, 1, 5, 10)):
            return result("rating scale", ("inferred", "conventional rating scale"))
        return result("rating scale", ("unsupported", "unusual scale"))
    if key in PHONE_KEYS:
        digits = re.sub(r"\D", "", str(value))[-10:]
        ok = len(digits) >= 7 and any(p.endswith(digits) or digits.endswith(p) for p in src.phones)
        return result("phone", ("supported", "") if ok else ("unsupported", "number not on page"))
    if key in TIME_KEYS:
        return result("time", _check_time(str(value), src))
    if key == "openingHours":
        return result("hours", _check_opening_hours(str(value), src))
    if key in URL_KEYS or (isinstance(value, str) and value.startswith(("http://", "https://"))):
        return result("url", _check_url(str(value), src))
    if key in ("priceCurrency", "currency"):
        return result("currency", _check_currency(str(value), src))
    if key == "addressRegion":
        return result("region", _check_region(str(value), src))
    if key == "addressCountry":
        return result("country", _check_country(str(value), src))
    if key in NUMBER_KEYS or isinstance(value, (int, float)):
        num = _as_number(value)
        if num is None:
            return result("text", _check_string(str(value), src))
        found = _number_supported(num, src)
        return result("number", ("supported", "") if found else ("unsupported", "number not on page"))
    if key in ("sku", "mpn", "gtin", "gtin8", "gtin12", "gtin13", "gtin14", "productID", "postalCode"):
        ident = re.escape(str(value).strip().lower())
        found = bool(ident) and re.search(rf"(?<![a-z0-9]){ident}(?![a-z0-9])", src.lower) is not None
        return result("identifier", ("supported", "") if found else ("unsupported", "identifier not on page"))
    if isinstance(value, str):
        return result("text", _check_string(value, src))
    return result("other", ("exempt", type(value).__name__))


def check_faithfulness(data: dict, src: SourceIndex) -> FaithfulnessResult:
    return FaithfulnessResult([classify(leaf, src) for leaf in iter_leaves(data)])
