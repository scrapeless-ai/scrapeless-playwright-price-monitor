"""Configurable product price monitor using Playwright and Scrapeless Agent Browser."""

import argparse
import csv
import hashlib
import html
import json
import os
import re
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from dotenv import load_dotenv
from playwright.sync_api import Error as BrowserError, sync_playwright

ENDPOINT = "wss://browser.scrapeless.com/api/v2/browser"
FIELDS = ["id", "title", "currency", "previous_price", "current_price", "delta", "status", "url", "screenshot"]


class MonitorError(Exception):
    """Safe, actionable error that contains no browser connection URL."""


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def load_products(path):
    products = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(products, list) or not 1 <= len(products) <= 10:
        raise MonitorError("Configure between one and ten product pages.")
    seen = set()
    urls = set()
    for item in products:
        if not isinstance(item, dict):
            raise MonitorError("Each product must have an id and a URL.")
        product_id, url = item.get("id", ""), item.get("url", "")
        if not isinstance(product_id, str) or not re.fullmatch(r"[a-z0-9-]{1,64}", product_id) or product_id in seen:
            raise MonitorError("Product ids must be unique lowercase slugs (1-64 characters).")
        if not isinstance(url, str):
            raise MonitorError("Product URL must be a string.")
        parsed = urlsplit(url)
        if (parsed.scheme not in {"https", "http"} or not parsed.hostname or
                parsed.username is not None or parsed.password is not None or url in urls):
            raise MonitorError("Use distinct HTTP(S) product URLs without embedded credentials.")
        for field in ("title_selector", "price_selector"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise MonitorError(f"Product {product_id} requires {field}.")
        if not isinstance(item.get("currency"), str) or not re.fullmatch(r"[A-Z]{3}", item["currency"]):
            raise MonitorError(f"Product {product_id} requires a three-letter currency code.")
        if "price_attribute" in item and (not isinstance(item["price_attribute"], str) or not item["price_attribute"].strip()):
            raise MonitorError("price_attribute must be a nonempty attribute name when supplied.")
        validate_price_format(item.get("price_format"))
        seen.add(product_id)
        urls.add(url)
    return products


def fingerprint(products):
    canonical = sorted(products, key=lambda p: p["id"])
    return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()


def validate_price_format(spec):
    if not isinstance(spec, dict) or set(spec) != {"prefix", "suffix", "decimal_separator", "thousands_separator"}:
        raise MonitorError("price_format needs prefix, suffix, decimal_separator and thousands_separator.")
    if not all(isinstance(value, str) for value in spec.values()):
        raise MonitorError("All price_format values must be strings.")
    decimal, grouping = spec["decimal_separator"], spec["thousands_separator"]
    if decimal not in {".", ","} or grouping not in {"", ".", ",", " ", "\u00a0", "\u202f"} or decimal == grouping:
        raise MonitorError("Choose a dot/comma decimal separator and a distinct optional grouping separator.")


def parse_price(raw, spec):
    """Parse exactly one configured nonnegative amount; never guess a currency/locale."""
    validate_price_format(spec)
    if not isinstance(raw, str):
        raise MonitorError("Price text or configured price attribute is missing.")
    text = raw.strip()
    prefix, suffix = spec["prefix"], spec["suffix"]
    if not text.startswith(prefix) or suffix and not text.endswith(suffix):
        raise MonitorError("Price prefix or suffix does not match the configured format.")
    text = text[len(prefix):]
    if suffix:
        text = text[:-len(suffix)]
    text = text.strip()
    decimal, grouping = spec["decimal_separator"], spec["thousands_separator"]
    integer = r"[0-9]+"
    if grouping:
        integer = rf"(?:[0-9]+|[0-9]{{1,3}}(?:{re.escape(grouping)}[0-9]{{3}})+)"
    if not re.fullmatch(integer + rf"(?:{re.escape(decimal)}[0-9]{{1,2}})?", text):
        raise MonitorError("Expected one price with at most two decimal places; check selector and price_format.")
    if grouping:
        text = text.replace(grouping, "")
    return f"{Decimal(text.replace(decimal, '.')):.2f}"


def extract_product(page, product):
    """Require one title and one current-price element, even on another storefront."""
    title = page.locator(product["title_selector"])
    price = page.locator(product["price_selector"])
    title.wait_for(state="visible")
    price.wait_for(state="attached" if product.get("price_attribute") else "visible")
    if title.count() != 1 or price.count() != 1:
        raise MonitorError(f"Product {product['id']} selectors must each match exactly one element.")
    name = title.inner_text().strip()
    raw = price.get_attribute(product["price_attribute"]) if product.get("price_attribute") else price.inner_text()
    if not name:
        raise MonitorError("Product title is missing.")
    amount = parse_price(raw, product["price_format"])
    return name, raw.strip(), amount


@contextmanager
def output_lock(output):
    # OS locks are released if the process exits; the sidecar is deliberately retained.
    if os.name == "nt":
        import msvcrt
        handle = (output / ".monitor.lock").open("a+b")
        if handle.seek(0, 2) == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            handle.close()
            raise MonitorError("Output is busy; wait for the running collector.") from None
        unlock = lambda: (handle.seek(0), msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1))
    else:
        import fcntl
        handle = (output / ".monitor.lock").open("a+b")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise MonitorError("Output is busy; wait for the running collector.") from None
        unlock = lambda: fcntl.flock(handle, fcntl.LOCK_UN)
    try:
        yield
    finally:
        unlock()
        handle.close()


def previous_snapshot(output, config_hash):
    pointer = output / "latest.json"
    if not pointer.exists():
        return None
    latest = json.loads(pointer.read_text(encoding="utf-8"))
    run_id = latest.get("run_id", "")
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise MonitorError("Invalid latest pointer; preserve output and inspect latest.json.")
    data = (output / "runs" / run_id / "snapshot.json").read_bytes()
    if hashlib.sha256(data).hexdigest() != latest.get("snapshot_sha256"):
        raise MonitorError("Baseline integrity check failed; preserve the previous artifacts.")
    snapshot = json.loads(data)
    if snapshot.get("config_hash") != config_hash:
        raise MonitorError("Product configuration changed; use a new output directory.")
    return snapshot


def compare(current, previous):
    old = {p["id"]: p for p in previous["products"]} if previous else {}
    if previous and (previous["config_hash"] != current["config_hash"] or
                     set(old) != {p["id"] for p in current["products"]}):
        raise MonitorError("Snapshots are not comparable.")
    rows = []
    for product in current["products"]:
        prior = old.get(product["id"])
        delta = ""
        status = "baseline"
        if prior:
            if prior["currency"] != product["currency"]:
                status = "currency_changed"
            else:
                change = Decimal(product["price"]) - Decimal(prior["price"])
                delta = f"{change:.2f}"
                status = "increased" if change > 0 else "decreased" if change < 0 else "unchanged"
        rows.append({"id": product["id"], "title": product["title"], "currency": product["currency"],
                     "previous_price": prior["price"] if prior else "", "current_price": product["price"],
                     "delta": delta, "status": status, "url": product["url"],
                     "screenshot": product.get("screenshot", "")})
    return rows


def render_report(path, snapshot, previous, rows):
    escape = lambda value: html.escape(str(value), quote=True)
    header = "".join(f"<th>{escape(k.replace('_', ' ').title())}</th>" for k in FIELDS[:7])
    body = "".join("<tr>" + "".join(f"<td>{escape(r[k])}</td>" for k in FIELDS[:7]) + "</tr>" for r in rows)
    pictures = "".join(f'<figure><a href="{escape(p["screenshot"])}"><img src="{escape(p["screenshot"])}" alt="{escape(p["title"])} product page"></a><figcaption>{escape(p["title"])} - {escape(p["currency"])} {escape(p["price"])}<br>{escape(p["observed_at"])}</figcaption></figure>'
                       for p in snapshot["products"] if p.get("screenshot"))
    basis = previous["run_id"] if previous else "None - first baseline"
    path.write_text(f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Price monitoring report</title><style>
*{{box-sizing:border-box}}body{{font:16px/1.6 system-ui,sans-serif;margin:0;background:#f3f7f6;color:#102b2a}}
main{{max-width:1240px;margin:auto;padding:40px 24px}}h1{{font-size:36px;line-height:1.2}}.label{{color:#087d69;font-weight:700;letter-spacing:.1em}}
.meta{{overflow-wrap:anywhere}}.table{{overflow-x:auto;background:white;border:1px solid #d6e3de;border-radius:12px}}
table{{border-collapse:collapse;width:100%;white-space:nowrap}}td,th{{padding:14px;text-align:left;border-bottom:1px solid #e3eae7}}th{{background:#103d37;color:white}}
.gallery{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:20px;margin-top:24px}}
figure{{margin:0;background:white;padding:12px;border-radius:12px}}img{{width:100%;height:auto;border:1px solid #ddd}}figcaption{{font-size:14px}}
a{{color:#087d69}}code{{font-size:13px}}@media(max-width:500px){{main{{padding:24px 16px}}h1{{font-size:28px}}}}</style>
<main><div class="label">SCRAPELESS / PLAYWRIGHT</div><h1>Product prices. A traceable snapshot.</h1>
<p>{escape(snapshot['mode'])}. Prices reflect the configured page, offer and currency.</p>
<p class="meta">Completed: {escape(snapshot['completed_at'])}<br>Run: <code>{escape(snapshot['run_id'])}</code><br>Compared with: <code>{escape(basis)}</code></p>
<div class="table"><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>
<p>Delta = current minus previous, in the same currency. A blank delta means no comparable prior price. Missing data is an error, never a zero price.</p>
<p><a href="snapshot.json">JSON snapshot</a> &middot; <a href="changes.csv">CSV report</a></p><div class="gallery">{pictures}</div></main></html>''', encoding="utf-8")


def write_reports(run_dir, snapshot, previous):
    rows = compare(snapshot, previous)
    write_json(run_dir / "snapshot.json", snapshot)
    with (run_dir / "changes.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        # Avoid formula execution when data is opened by spreadsheet software.
        writer.writerows({k: "'" + v if k in {"title", "id"} and v.lstrip().startswith(("=", "+", "-", "@")) else v
                          for k, v in row.items()} for row in rows)
    render_report(run_dir / "report.html", snapshot, previous, rows)
    return rows


def collect(products, run_dir, key):
    endpoint = ENDPOINT + "?" + urlencode({"token": key, "sessionTTL": 900, "sessionName": "price-monitor", "proxyCountry": "ANY"})
    with sync_playwright() as playwright:
        browser = None
        try:
            browser = playwright.chromium.connect_over_cdp(endpoint, timeout=45000)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            page.set_viewport_size({"width": 1280, "height": 900})
            page.set_default_timeout(20000)
            observations = []
            for index, product in enumerate(products):
                if index:
                    time.sleep(1)
                response = page.goto(product["url"], wait_until="domcontentloaded", timeout=45000)
                if response is None or response.status != 200 or page.url != product["url"]:
                    raise MonitorError("Navigation did not return HTTP 200 at the configured URL; use the final product-detail URL.")
                title, raw, price = extract_product(page, product)
                screenshot = f"screenshots/{product['id']}.png"
                page.screenshot(path=str(run_dir / screenshot), full_page=True, timeout=20000)
                observations.append({**product, "title": title, "raw_price": raw, "price": price,
                                     "observed_at": utc_now(), "screenshot": screenshot})
                print(f"Collected {product['id']}: {product['currency']} {price}", flush=True)
            return observations
        except BrowserError as exc:
            # Playwright exceptions can contain the token-bearing WebSocket URL.
            detail = str(exc).splitlines()[0].replace(key, "[REDACTED]")
            detail = re.sub(r"(?:wss?|https?)://\S+", "[URL REDACTED]", detail)
            raise MonitorError(f"Browser operation failed: {detail}. Check API access, balance, connectivity and configured selectors. No automatic retry was made.") from None
        finally:
            if browser is not None:
                try:
                    browser.close()
                except BrowserError:
                    pass  # The remote TTL is a fallback if the connection is already gone.


def run(products, output, key):
    output.mkdir(parents=True, exist_ok=True)
    with output_lock(output):
        config_hash = fingerprint(products)
        previous = previous_snapshot(output, config_hash)
        run_id = uuid.uuid4().hex
        run_dir = output / "runs" / run_id
        (run_dir / "screenshots").mkdir(parents=True)
        started = utc_now()
        try:
            observations = collect(products, run_dir, key)
            snapshot = {"schema_version": 2, "run_id": run_id, "config_hash": config_hash,
                        "mode": "Live browser observation", "started_at": started,
                        "completed_at": utc_now(), "products": observations}
            rows = write_reports(run_dir, snapshot, previous)
            pointer = {"run_id": run_id, "snapshot_sha256": hashlib.sha256((run_dir / "snapshot.json").read_bytes()).hexdigest()}
            temporary = output / ".latest.tmp"
            write_json(temporary, pointer)
            temporary.replace(output / "latest.json")
        except Exception:
            write_json(run_dir / "error.json", {"run_id": run_id, "status": "failed", "recorded_at": utc_now(),
                                               "message": "Collection or export failed; baseline was not advanced."})
            raise
        print(f"Saved {len(rows)} prices and {len(rows)} report rows.")
        print(f"Report: {run_dir / 'report.html'}")
        return run_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("products.json"))
    parser.add_argument("--output", type=Path, default=Path("output"))
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--check-config", action="store_true", help="Validate configuration only; no browser or service request")
    args = parser.parse_args()
    load_dotenv(args.env_file, override=False)
    key = os.getenv("SCRAPELESS_API_KEY", "").strip()
    try:
        products = load_products(args.config)
        if args.check_config:
            print(f"Configuration valid: {len(products)} products. No pages visited; selectors and currencies still require page verification.")
            return 0
        if not key or key == "YOUR_SCRAPELESS_API_KEY":
            raise MonitorError("Set SCRAPELESS_API_KEY in the environment or .env before running.")
        run(products, args.output, key)
    except MonitorError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        print("Error: invalid configuration, baseline or filesystem state; preserve artifacts and inspect inputs.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted. The last complete baseline was retained.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
