<p align="center">
  <a href="https://app.scrapeless.com/passport/login?utm_source=github&amp;utm_medium=referral&amp;utm_campaign=scrapeless-playwright-price-monitor&amp;utm_content=repository-readme"><img src="assets/banner.png" alt="Price Monitor with Scrapeless: Python, Playwright and three sandbox products" width="100%" /></a>
</p>

# Scrapeless Playwright Price Monitor

Monitor configurable product pages with Python, Playwright and Scrapeless Agent Browser; save price snapshots, comparison reports and page screenshots. The included demo starts with three products.

**[$5 free credits · No credit card required → Sign up](https://app.scrapeless.com/passport/login?utm_source=github&utm_medium=referral&utm_campaign=scrapeless-playwright-price-monitor&utm_content=repository-readme)**

<p align="center">
  <a href="https://app.scrapeless.com/passport/login?utm_source=github&amp;utm_medium=referral&amp;utm_campaign=scrapeless-playwright-price-monitor&amp;utm_content=repository-readme"><img src="assets/start-free.png" alt="Get started with Scrapeless" width="161" height="28" /></a>
  <a href="https://www.scrapeless.com/en/blog?utm_source=github&amp;utm_medium=referral&amp;utm_campaign=scrapeless-playwright-price-monitor&amp;utm_content=repository-readme"><img src="assets/blog.png" alt="Read Scrapeless guides" width="168" height="28" /></a>
  <a href="https://x.com/Scrapelessteam?utm_source=github&amp;utm_medium=referral&amp;utm_campaign=scrapeless-playwright-price-monitor&amp;utm_content=repository-readme"><img src="assets/x.png" alt="Follow Scrapeless on X" width="140" height="28" /></a>
  <a href="https://www.linkedin.com/company/scrapeless/?utm_source=github&amp;utm_medium=referral&amp;utm_campaign=scrapeless-playwright-price-monitor&amp;utm_content=repository-readme"><img src="assets/linkedin.png" alt="Follow Scrapeless on LinkedIn" width="190" height="28" /></a>
</p>

- **Connection guide:** [Playwright and Agent Browser](https://docs.scrapeless.com/en/docs/browser-crawl/agent-browser/playwright/?utm_source=github&utm_medium=referral&utm_campaign=scrapeless-playwright-price-monitor&utm_content=repository-readme)
- **Entry point:** [`price_monitor.py`](price_monitor.py)
- **Input:** [`products.json`](products.json), containing three example products. Other HTTP(S) storefronts use their own selectors, currencies and price formats.

## Quick start

Use Python 3.10 or newer and a Scrapeless account with Agent Browser access and available credits. The validated environment used Python 3.12, Playwright 1.65.0 and python-dotenv 1.2.4. The commands below use a POSIX shell.

Download the project source and open the directory containing `price_monitor.py`. Create an environment and install the pinned dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Get your key from the [Scrapeless dashboard](https://app.scrapeless.com/passport/login?utm_source=github&utm_medium=referral&utm_campaign=scrapeless-playwright-price-monitor&utm_content=repository-readme) and replace the placeholder in `.env`:

```dotenv
SCRAPELESS_API_KEY=YOUR_SCRAPELESS_API_KEY
```

An existing `SCRAPELESS_API_KEY` environment variable takes precedence over `.env`. Keep the real key private. You do not need `playwright install` for the cloud collection route: Chromium runs in Agent Browser.

Run the first collection, then run it again when you want a second observation:

```bash
python price_monitor.py
python price_monitor.py
```

Each invocation opens one cloud session and visits the configured product pages sequentially (1 to 10 products). It makes no automatic retries. This is on-demand monitoring; no schedule is installed.

The command prints the new report path. Run `python view_report.py` to open the last complete `report.html` in a browser. The viewer makes no service request and does not imply that a failed collection succeeded. The report contains a three-row comparison and links to the saved JSON, CSV and screenshots. `output/latest.json` identifies the most recent complete run. The first run has `baseline` rows and blank previous prices/deltas. The second compares against the first complete run.

```text
output/
  latest.json
  runs/<run-id>/
    snapshot.json
    changes.csv
    report.html
    screenshots/
      light-in-the-attic.png
      tipping-the-velvet.png
      soumission.png
```

The store is a [web-scraping sandbox](https://books.toscrape.com/); its prices are randomly assigned demonstration values. Repeating the collection may produce three `unchanged` rows. That is a valid comparison, not a collection failure.

## Read the price report

Each snapshot retains product ID, requested URL, title, original price text, normalized price, currency, observation time in UTC and screenshot path. Decimal strings preserve two fractional digits; calculations use `Decimal`.

| CSV status | Meaning | Delta |
| --- | --- | --- |
| `baseline` | No previous complete run | Blank |
| `decreased` | Current price is lower | Negative |
| `increased` | Current price is higher | Positive |
| `unchanged` | Same price and currency | `0.00` |
| `currency_changed` | Currency differs; no numeric comparison | Blank |

`delta = current_price - previous_price`. GBP 51.77 to GBP 49.77 would produce `-2.00`; this example is illustrative. Each product declares its currency and exact price format. Different products may use GBP, USD, EUR or another three-letter code; no currency conversion is performed.

A page failure, missing selector, invalid price or screenshot failure stops the run. Partial screenshots and a sanitized `error.json` can remain in the failed run directory. The process exits nonzero and does not advance `latest.json`. That pointer can still refer to an older success; check the current command's exit status before treating it as a fresh result.

## Choose another product or storefront

The hostname is not hardcoded. For each product, configure:

| Field | Meaning |
| --- | --- |
| `id` | Stable local label, unique across this configuration; lowercase letters, digits and hyphens, 1-64 characters |
| `url` | Final HTTP(S) product-detail URL, without embedded login credentials |
| `title_selector` | CSS selector matching exactly one visible product title |
| `price_selector` | CSS selector matching exactly one current price |
| `currency` | Confirmed three-letter currency code; do not infer it solely from a symbol |
| `price_format` | Exact prefix/suffix and decimal/thousands separators |
| `price_attribute` | Optional attribute such as `content`; otherwise visible element text is used |

For example, the same collector can read a second public training site using this one-product configuration:

```json
[
  {
    "id": "chocolate-box",
    "url": "https://web-scraping.dev/product/1",
    "title_selector": ".product-card .product-title",
    "price_selector": ".product-card .product-price",
    "currency": "USD",
    "price_format": {
      "prefix": "$",
      "suffix": "",
      "decimal_separator": ".",
      "thousands_separator": ","
    }
  }
]
```

Save it as `products-custom.json`. Inspect the target title and current-price elements in browser developer tools and replace the URL/selectors/format with those of your own page. A selector copied from another storefront is not portable. This parser accepts one nonnegative price with at most two fractional digits, then stores two decimal places. Ranges and multiple amounts are rejected rather than guessed.

```bash
python price_monitor.py --config products-custom.json --check-config
python price_monitor.py --config products-custom.json --output output-custom
python view_report.py --output output-custom
```

Run the next command only after the preceding command succeeds. The configuration check verifies the schema, not remote selector matches, currency accuracy or site access. [`examples/products-mixed.json`](examples/products-mixed.json) demonstrates different hosts, selectors and GBP/USD records in one batch. Use a new output directory when migrating an old id/url-only configuration or changing extraction settings.

## Configuration and storage

```bash
python price_monitor.py --config products.json --output output --env-file .env
```

| Option | Default | Purpose |
| --- | --- | --- |
| `--config` | `products.json` | 1 to 10 distinct HTTP(S) product URLs with unique IDs and per-product extraction rules |
| `--output` | `output` | Local run history and the last complete baseline |
| `--env-file` | `.env` | Optional dotenv file; environment values take precedence |
| `--check-config` | Off | Validate configuration only, without browser/API requests |

Paths are relative to the current directory. Reuse the same output directory to retain history. If the product configuration changes, select a new output directory; comparisons across different configurations are rejected. The previous snapshot hash is checked before use. Keep local storage and allow the current collector to finish before starting another against the same directory. Do not delete `.monitor.lock` while a collector is running.

The connection uses `wss://browser.scrapeless.com/api/v2/browser`, a URL-encoded token, `sessionTTL=900` seconds and `proxyCountry=ANY`. Connection and page-navigation timeouts are 45 seconds each; selector and screenshot timeouts are 20 seconds. Browser cleanup runs on success or error, with the remote TTL as a fallback. Connection URLs and raw Playwright tracebacks are excluded from normal error output.

## Try a price change without a service request

```bash
python examples/compare_demo.py
```

Open `output/synthetic/report.html`. The constructed examples compare GBP 50.00 to 48.00, 40.00 to 43.00 and 30.00 to 30.00. They show `decreased`, `increased` and `unchanged` respectively. They make no browser/API requests, contain no product screenshots and do not update the live baseline.

## Scope and troubleshooting

The collector accepts different HTTP(S) hosts through per-product extraction settings. It requires one visible title and one current-price element, or a configured price attribute. Login, clicking variant options, iframe/shadow-root navigation, pagination, tax/shipping normalization, notifications and scheduling need additional work. Pages are observed sequentially, not as a simultaneous market snapshot. No CAPTCHA or anti-bot performance claim follows from this sandbox exercise.

| Symptom | Action |
| --- | --- |
| Missing API key | Replace `.env` placeholder; check for an overriding environment value |
| Browser connection failure | Check product access, balance and WebSocket connectivity before rerunning |
| Page/price extraction failure | Inspect the configured title/price selectors and price_format; each must identify the intended product and one price |
| Output is busy | Wait for the current collector; use a separate output directory for independent work |
| Baseline integrity/configuration error | Preserve existing files and investigate; use a new output directory for a deliberately fresh history |
| All rows unchanged | Verify current run ID/time and screenshots; a fixed-price sandbox commonly produces unchanged values |

## Development

The standard-library test suite uses controlled inputs and makes no paid requests:

```bash
python -m unittest discover -s tests -v
```

Tests cover strict money parsing, exact deltas, first baselines, currency/configuration mismatches, HTML/CSV output safety, baseline integrity, concurrent collectors and failure protection. Unit tests are separate from live service validation. To run the additional controlled browser pipeline test with an installed local Chrome, use `TEST_LOCAL_BROWSER=1 python -m unittest discover -s tests -v`; this test uses local route fixtures and makes no cloud requests.

## License

[MIT](LICENSE). Scrapeless service access requires a separate account and credentials.

## Related projects

- [Scrapeless Python SDK](https://github.com/scrapeless-ai/sdk-python?utm_source=github&utm_medium=referral&utm_campaign=scrapeless-playwright-price-monitor&utm_content=repository-readme): access Scrapeless services through the maintained SDK.
- [Scrapeless Python SERP Monitor](https://github.com/scrapeless-ai/scrapeless-python-serp-monitor?utm_source=github&utm_medium=referral&utm_campaign=scrapeless-playwright-price-monitor&utm_content=repository-readme): monitor search rankings with historical snapshots.

## Learn more

- [Agent Browser getting started](https://docs.scrapeless.com/en/docs/browser-crawl/agent-browser/quickstart/?utm_source=github&utm_medium=referral&utm_campaign=scrapeless-playwright-price-monitor&utm_content=repository-readme)
- [Playwright CDP reference](https://playwright.dev/python/docs/api/class-browsertype#browser-type-connect-over-cdp)

## Contact us

For code issues, use the issue tracker of the repository hosting this project and include reproduction steps and a sanitized error. For product help, contact the [Scrapeless community](https://t.me/scrapeless?utm_source=github&utm_medium=referral&utm_campaign=scrapeless-playwright-price-monitor&utm_content=repository-readme). Keep API keys and private connection URLs out of reports.
