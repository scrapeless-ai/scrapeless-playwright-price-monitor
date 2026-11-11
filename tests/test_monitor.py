import copy
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import price_monitor as monitor
import view_report

ROOT = Path(__file__).resolve().parents[1]


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.products = monitor.load_products(ROOT / "products.json")
        self.items = [{**p, "price": price, "currency": "GBP", "title": "Example book", "observed_at": "2026-01-01T00:00:00+00:00", "screenshot": ""}
                      for p, price in zip(self.products, ["10.10", "20.20", "30.30"])]
        self.snapshot = {"config_hash": monitor.fingerprint(self.products), "run_id": "example", "mode": "Synthetic test", "completed_at": "2026-01-01T00:00:00+00:00", "products": self.items}

    def test_strict_price_parser(self):
        spec = self.products[0]["price_format"]
        self.assertEqual(monitor.parse_price(" £51.77 \n", spec), "51.77")
        for bad in ("", "$51.77", "£NaN", "£-1.00", "£1.001", "£1,20.00", "£10.00 - £20.00", "£10.00 from £20.00"):
            with self.subTest(bad=bad), self.assertRaises(monitor.MonitorError):
                monitor.parse_price(bad, spec)

    def test_money_formats_do_not_guess_locale_or_currency(self):
        usd = {"prefix": "$", "suffix": "", "decimal_separator": ".", "thousands_separator": ","}
        eur = {"prefix": "", "suffix": "EUR", "decimal_separator": ",", "thousands_separator": "."}
        for raw, spec, expected in [("$1,299.00", usd, "1299.00"), ("$9.9", usd, "9.90"),
                                    ("$12", usd, "12.00"), ("1.299,95 EUR", eur, "1299.95")]:
            with self.subTest(raw=raw):
                self.assertEqual(monitor.parse_price(raw, spec), expected)
        with self.assertRaises(monitor.MonitorError):
            monitor.parse_price("1.299,95 EUR", usd)

    def test_price_format_requires_distinct_separators(self):
        spec = copy.deepcopy(self.products[0]["price_format"])
        spec["thousands_separator"] = "."
        with self.assertRaises(monitor.MonitorError):
            monitor.validate_price_format(spec)

    def test_extract_requires_one_title_and_one_price(self):
        page = MagicMock()
        title, price = MagicMock(), MagicMock()
        page.locator.side_effect = [title, price]
        title.count.return_value = 1
        price.count.return_value = 2
        with self.assertRaises(monitor.MonitorError):
            monitor.extract_product(page, self.products[0])

    def test_extract_can_read_configured_attribute(self):
        page = MagicMock()
        title, price = MagicMock(), MagicMock()
        page.locator.side_effect = [title, price]
        title.count.return_value = price.count.return_value = 1
        title.inner_text.return_value = "Example item"
        price.get_attribute.return_value = "19.95"
        product = copy.deepcopy(self.products[0])
        product["price_attribute"] = "content"
        product["price_format"]["prefix"] = ""
        self.assertEqual(monitor.extract_product(page, product), ("Example item", "19.95", "19.95"))
        price.wait_for.assert_called_once_with(state="attached")

    def test_decimal_deltas_and_first_baseline(self):
        first = monitor.compare(self.snapshot, None)
        self.assertTrue(all(r["status"] == "baseline" and r["delta"] == "" for r in first))
        after = copy.deepcopy(self.snapshot)
        after["products"][0]["price"] = "10.00"
        after["products"][1]["price"] = "20.21"
        rows = monitor.compare(after, self.snapshot)
        self.assertEqual([(r["status"], r["delta"]) for r in rows], [("decreased", "-0.10"), ("increased", "0.01"), ("unchanged", "0.00")])

    def test_currency_change_is_not_a_price_delta(self):
        after = copy.deepcopy(self.snapshot)
        after["products"][0]["currency"] = "USD"
        row = monitor.compare(after, self.snapshot)[0]
        self.assertEqual((row["status"], row["delta"]), ("currency_changed", ""))

    def test_config_changes_are_not_comparable(self):
        after = copy.deepcopy(self.snapshot)
        after["config_hash"] = "changed"
        with self.assertRaises(monitor.MonitorError):
            monitor.compare(after, self.snapshot)

    def test_export_escapes_html_and_csv_formulas(self):
        with tempfile.TemporaryDirectory() as directory:
            self.items[0]["title"] = '=HYPERLINK("https://example.invalid")<script>'
            monitor.write_reports(Path(directory), self.snapshot, None)
            report = (Path(directory) / "report.html").read_text()
            self.assertNotIn("<script>", report)
            with (Path(directory) / "changes.csv").open() as handle:
                row = next(csv.DictReader(handle))
            self.assertTrue(row["title"].startswith("'="))

    def test_failed_collection_keeps_baseline_and_records_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            with patch.object(monitor, "collect", return_value=self.items):
                monitor.run(self.products, output, "synthetic-test-key")
            before = (output / "latest.json").read_bytes()
            with patch.object(monitor, "collect", side_effect=monitor.MonitorError("Synthetic failure")):
                with self.assertRaises(monitor.MonitorError):
                    monitor.run(self.products, output, "synthetic-test-key")
            self.assertEqual((output / "latest.json").read_bytes(), before)
            self.assertEqual(len(list((output / "runs").glob("*/error.json"))), 1)

    def test_baseline_tampering_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            with patch.object(monitor, "collect", return_value=self.items):
                run_dir = monitor.run(self.products, output, "synthetic-test-key")
            (run_dir / "snapshot.json").write_text("{}")
            with self.assertRaises(monitor.MonitorError):
                monitor.previous_snapshot(output, monitor.fingerprint(self.products))

    @unittest.skipIf(sys.platform == "win32", "Nested process locks differ on Windows")
    def test_simultaneous_collector_is_blocked(self):
        with tempfile.TemporaryDirectory() as directory:
            with monitor.output_lock(Path(directory)):
                with self.assertRaises(monitor.MonitorError):
                    with monitor.output_lock(Path(directory)):
                        self.fail("Lock should not be acquired twice")

    def test_config_rejects_duplicate_urls_and_incomplete_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            for kind in ("duplicate", "credentials", "selector", "empty", "currency", "format"):
                items = copy.deepcopy(self.products)
                if kind == "duplicate":
                    items[1]["url"] = items[0]["url"]
                elif kind == "credentials":
                    items[0]["url"] = "https://user:password@example.com/item"
                elif kind == "selector":
                    del items[0]["price_selector"]
                elif kind == "currency":
                    items[0]["currency"] = "dollars"
                elif kind == "format":
                    del items[0]["price_format"]
                else:
                    items.clear()
                path.write_text(json.dumps(items))
                with self.subTest(kind=kind), self.assertRaises(monitor.MonitorError):
                    monitor.load_products(path)

    def test_config_supports_other_hosts_query_parameters_and_one_product(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            items = [copy.deepcopy(self.products[0])]
            items[0].update(url="https://shop.example/item/42?variant=blue", currency="USD", title_selector="h2.name", price_selector=".sale-price")
            path.write_text(json.dumps(items))
            self.assertEqual(monitor.load_products(path), items)

    def test_report_keeps_each_products_currency(self):
        with tempfile.TemporaryDirectory() as directory:
            self.items[1]["currency"] = "USD"
            self.items[1]["screenshot"] = "screenshots/example.png"
            monitor.write_reports(Path(directory), self.snapshot, None)
            report = (Path(directory) / "report.html").read_text()
            self.assertIn("USD 20.20", report)
            self.assertNotIn("GBP 20.20", report)

    def test_browser_errors_do_not_expose_connection_tokens(self):
        client = MagicMock()
        client.chromium.connect_over_cdp.side_effect = monitor.BrowserError(
            "Connection refused at wss://browser.example/?token=synthetic-private-value")
        with patch.object(monitor, "sync_playwright") as factory:
            factory.return_value.__enter__.return_value = client
            with self.assertRaises(monitor.MonitorError) as raised:
                monitor.collect(self.products, Path("unused"), "synthetic-private-value")
        self.assertNotIn("synthetic-private-value", str(raised.exception))
        self.assertNotIn("wss://", str(raised.exception))

    def test_viewer_opens_only_an_intact_complete_report(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            with patch.object(monitor, "collect", return_value=self.items):
                run_dir = monitor.run(self.products, output, "synthetic-test-key")
            self.assertEqual(view_report.report_path(output), (run_dir / "report.html").resolve())
            (run_dir / "snapshot.json").write_text("{}")
            with self.assertRaises(ValueError):
                view_report.report_path(output)


if __name__ == "__main__":
    unittest.main()
