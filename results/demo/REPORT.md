# JSON-LD faithfulness benchmark: results (demo: fictional pages, canned replies)

_Generated 2026-12-05 · prompt v1 · schema.org release 30.1 · 4 pages_

## Leaderboard

Sorted by hallucination rate (lower is better). A hallucinated value is one that cannot be traced to the page text the model was given.

| Model | Hallucination rate | Pages with ≥1 hallucination | Right type | Valid vocab | Required fields | Values / page | Agrees with site markup | Cost / page | Median latency |
|---|---|---|---|---|---|---|---|---|---|
| demo-careful | 0% | 0% | 100% | 100% | 88% | 15.2 | 100% (n=6) | $0.0001 | n/a |
| demo-sloppy | 39% | 100% | 75% | 75% | 69% | 9.0 | 67% (n=6) | $0.0001 | n/a |

## By vertical

| Model | ecommerce: hallucination / right type | home_services: hallucination / right type |
|---|---|---|
| demo-careful | 0% / 100% | 0% / 100% |
| demo-sloppy | 33% / 100% | 43% / 50% |

## What gets made up

Unsupported values by kind of field:

| Model | number | text | currency | availability | url | identifier | phone |
|---|---|---|---|---|---|---|---|
| demo-careful | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| demo-sloppy | 6 | 3 | 1 | 1 | 1 | 1 | 1 |

## Examples of unsupported values

| Model | Page | Field | Value | Why |
|---|---|---|---|---|
| demo-sloppy | fx-ec-daypack | `offers.priceCurrency` | USD | page looks like CAD |
| demo-sloppy | fx-ec-daypack | `offers.availability` | https://schema.org/InStock | no in-stock cue on page |
| demo-sloppy | fx-ec-kettle | `sameAs[0]` | https://www.instagram.com/ridgelinegoods | URL not shown on page |
| demo-sloppy | fx-ec-kettle | `offers.price` | 139.00 | number not on page |
| demo-sloppy | fx-ec-kettle | `aggregateRating.reviewCount` | 2120 | number not on page |
| demo-sloppy | fx-hs-hvac | `email` | info@mesabreeze-hvac.example | text not on page |
| demo-sloppy | fx-hs-hvac | `foundingDate` | 2012 | text not on page |
| demo-sloppy | fx-hs-hvac | `address.streetAddress` | 1234 E Main St | text not on page |
| demo-sloppy | fx-hs-hvac | `address.postalCode` | 85201 | identifier not on page |
| demo-sloppy | fx-hs-plumber | `telephone` | (303) 555-0124 | number not on page |
| demo-sloppy | fx-hs-plumber | `geo.latitude` | 39.7047 | number not on page |
| demo-sloppy | fx-hs-plumber | `geo.longitude` | -105.0814 | number not on page |
| demo-sloppy | fx-hs-plumber | `aggregateRating.ratingValue` | 4.9 | number not on page |
| demo-sloppy | fx-hs-plumber | `aggregateRating.reviewCount` | 187 | number not on page |

## Disagreements with the site's own markup

The site's markup is not ground truth (it can be stale or hold data the page doesn't show), so these are leads to read, not automatic errors.

| Model | Page | Field | Model said | Site markup says |
|---|---|---|---|---|
| demo-sloppy | fx-ec-kettle | price | 139.00 | 129.00 |
| demo-sloppy | fx-ec-kettle | reviewCount | 2120 | 212 |

## Types that don't exist in schema.org

`PlumbingService` ×1

---
See the README for how each metric is computed and what it does not measure.
