"""Optional controlled browser test: TEST_LOCAL_BROWSER=1 python -m unittest discover -s tests -v."""

import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import price_monitor as monitor


@unittest.skipUnless(os.getenv("TEST_LOCAL_BROWSER") == "1", "Optional local Chrome browser test")
class BrowserPipelineTests(unittest.TestCase):
    def test_different_hosts_selectors_and_formats_through_complete_pipeline(self):
        products = [
            {"id": "shop-a-bag", "url": "https://shop-a.example/item/bag", "title_selector": "h1.item-name",
             "price_selector": "#sale-price", "currency": "USD", "price_format":
             {"prefix": "$", "suffix": "", "decimal_separator": ".", "thousands_separator": ","}},
            {"id": "shop-b-lamp", "url": "https://shop-b.example/p/lamp?variant=small", "title_selector": "h2.name",
             "price_selector": ".current", "currency": "EUR", "price_format":
             {"prefix": "", "suffix": "EUR", "decimal_separator": ",", "thousands_separator": "."}},
        ]
        pages = {
            products[0]["url"]: '<h1 class="item-name">Example bag</h1><span id="sale-price">$1,299.00</span>',
            products[1]["url"]: '<h2 class="name">Example lamp</h2><div class="current">1.299,95 EUR</div>',
        }
        with tempfile.TemporaryDirectory() as directory, sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            context = browser.new_context()
            context.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html", body=pages[route.request.url]))

            @contextmanager
            def attached():
                yield SimpleNamespace(chromium=SimpleNamespace(connect_over_cdp=lambda *args, **kwargs: browser))

            output = Path(directory)
            config = output / "products.json"
            config.write_text(json.dumps(products))
            with patch.object(monitor, "sync_playwright", attached):
                run_dir = monitor.run(monitor.load_products(config), output, "synthetic-test-key")
            saved = json.loads((run_dir / "snapshot.json").read_text())
            self.assertEqual([(p["currency"], p["price"]) for p in saved["products"]], [("USD", "1299.00"), ("EUR", "1299.95")])
            self.assertTrue((output / "latest.json").is_file())
            self.assertEqual(len(list((run_dir / "screenshots").glob("*.png"))), 2)
            self.assertIn("Example lamp", (run_dir / "report.html").read_text())
