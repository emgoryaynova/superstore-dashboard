"""Генерирует sample_data/superstore_sample.csv с реалистичными данными
в формате, идентичном реальной Google Sheet (superstore_sales)."""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(42)

REGIONS = {
    "West": ["California", "Washington", "Oregon", "Nevada", "Arizona"],
    "East": ["New York", "Pennsylvania", "Virginia", "Florida", "Massachusetts"],
    "Central": ["Texas", "Illinois", "Michigan", "Indiana", "Ohio"],
    "South": ["Georgia", "Tennessee", "Kentucky", "Louisiana", "Alabama"],
}
CATEGORIES = {
    "Office Supplies": ["Paper", "Binders", "Storage", "Art", "Labels", "Envelopes", "Fasteners", "Appliances", "Supplies"],
    "Furniture": ["Chairs", "Tables", "Bookcases", "Furnishings"],
    "Technology": ["Phones", "Accessories", "Machines", "Copiers"],
}
SEGMENTS = ["Consumer", "Corporate", "Home Office"]
SHIP_MODES = ["Standard Class", "Second Class", "First Class", "Same Day"]
SHIP_MODE_WEIGHTS = [0.6, 0.2, 0.15, 0.05]

start_date = date(2023, 1, 1)
end_date = date(2026, 4, 30)
total_days = (end_date - start_date).days

rows = []
order_counter = 100000
for i in range(1, 4001):
    od = start_date + timedelta(days=random.randint(0, total_days))
    ship_mode = random.choices(SHIP_MODES, weights=SHIP_MODE_WEIGHTS)[0]
    ship_lag = {"Same Day": 0, "First Class": random.randint(1, 3),
                "Second Class": random.randint(2, 5), "Standard Class": random.randint(3, 7)}[ship_mode]
    sd = od + timedelta(days=ship_lag)

    region = random.choice(list(REGIONS.keys()))
    state = random.choice(REGIONS[region])
    segment = random.choices(SEGMENTS, weights=[0.5, 0.3, 0.2])[0]
    category = random.choices(list(CATEGORIES.keys()), weights=[0.6, 0.2, 0.2])[0]
    sub = random.choice(CATEGORIES[category])

    # Цена зависит от категории
    base_price = {"Office Supplies": random.uniform(5, 200),
                  "Furniture": random.uniform(80, 1500),
                  "Technology": random.uniform(50, 2000)}[category]
    qty = random.randint(1, 12)
    discount = random.choices([0, 0.1, 0.2, 0.4, 0.7, 0.8], weights=[0.55, 0.15, 0.15, 0.08, 0.04, 0.03])[0]
    sales = round(base_price * qty * (1 - discount), 3)
    # Прибыль зависит от скидки (большие скидки — отрицательная прибыль)
    profit_margin = random.uniform(0.15, 0.35) - discount * random.uniform(0.8, 1.5)
    profit = round(sales * profit_margin, 4)

    year = od.year
    region_prefix = "CA" if region == "East" and random.random() < 0.05 else "US"
    order_id = f"{region_prefix}-{year}-{order_counter}"
    order_counter += 1

    rows.append({
        "Row ID": i,
        "Order ID": order_id,
        "Order Date": od.strftime("%Y-%m-%d"),
        "Ship Date": sd.strftime("%Y-%m-%d"),
        "Ship Mode": ship_mode,
        "Customer ID": f"CU-{random.randint(10000, 99999)}",
        "Customer Name": f"Customer {random.randint(1, 800)}",
        "Segment": segment,
        "Country/Region": "United States",
        "City": state + " City",
        "State/Province": state,
        "Postal Code": random.randint(10000, 99999),
        "Region": region,
        "Product ID": f"PRD-{random.randint(10000, 99999)}",
        "Category": category,
        "Sub-Category": sub,
        "Product Name": f"{sub} item {random.randint(1, 200)}",
        "Sales": sales,
        "Quantity": qty,
        "Discount": discount,
        "Profit": profit,
    })

sample_dir = Path(__file__).resolve().parent.parent / "sample_data"
sample_dir.mkdir(parents=True, exist_ok=True)

out = sample_dir / "superstore_sample.csv"
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
print(f"Wrote {len(rows)} rows to {out}")

# Returns: ~7% заказов с возвратом, причём убыточные заказы возвращают чаще,
# и в категориях Furniture / Tables / Bookcases возвратов больше.
returned_orders = []
seen = set()
for r in rows:
    if r["Order ID"] in seen:
        continue
    seen.add(r["Order ID"])
    base_p = 0.05
    if r["Profit"] < 0:
        base_p += 0.10
    if r["Sub-Category"] in ("Tables", "Bookcases", "Machines"):
        base_p += 0.08
    if random.random() < base_p:
        returned_orders.append(r["Order ID"])

returns_path = sample_dir / "returns_sample.csv"
with returns_path.open("w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["Order ID", "Returned"])
    for oid in returned_orders:
        w.writerow([oid, "Yes"])
print(f"Wrote {len(returned_orders)} returned orders to {returns_path}")

# People: справочник Region → Regional Manager
people_path = sample_dir / "people_sample.csv"
people_rows = [
    ("Regional Manager", "Region"),
    ("Sadie Pawthorne", "West"),
    ("Chuck Magee", "East"),
    ("Roxanne Rodriguez", "Central"),
    ("Fred Suzuki", "South"),
]
with people_path.open("w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerows(people_rows)
print(f"Wrote {len(people_rows) - 1} managers to {people_path}")
