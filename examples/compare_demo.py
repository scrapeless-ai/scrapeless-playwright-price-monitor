"""Write a synthetic comparison without a browser, API key or service request."""

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from price_monitor import fingerprint, load_products, write_reports


def main():
    root = Path(__file__).resolve().parents[1]
    products = load_products(root / "products.json")
    # These fixed values are intentionally constructed, not collected observations.
    titles = ["Example book A", "Example book B", "Example book C"]
    previous = {"schema_version": 2, "run_id": "synthetic-before", "mode": "Synthetic comparison - no browser request",
                "config_hash": fingerprint(products), "started_at": "Not observed - synthetic input",
                "completed_at": "Not observed - synthetic input", "products": [
                    {**p, "title": title, "price": price, "currency": "GBP", "observed_at": "Not observed - synthetic input", "screenshot": ""}
                    for p, title, price in zip(products, titles, ["50.00", "40.00", "30.00"])]}
    current = copy.deepcopy(previous)
    current["run_id"] = "synthetic-after"
    for p, price in zip(current["products"], ["48.00", "43.00", "30.00"]):
        p["price"] = price
    output = root / "output" / "synthetic"
    output.mkdir(parents=True, exist_ok=True)
    write_reports(output, current, previous)
    print("Synthetic comparison only: decreased -2.00; increased 3.00; unchanged 0.00.")
    print(f"Report: {output / 'report.html'}")


if __name__ == "__main__":
    main()
