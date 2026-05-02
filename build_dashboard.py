"""
build_dashboard.py — собирает статический index.html с дашбордом по данным
Superstore Sales из Google Sheets (или локального CSV для теста).

Запуск:
    # из Google Sheets (нужен GOOGLE_CREDENTIALS_JSON и SHEET_ID в env)
    python build_dashboard.py

    # локально из CSV
    python build_dashboard.py --csv sample_data/superstore_sample.csv

Выход: index.html в корне проекта.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parent
TEMPLATES_DIR = ROOT / "templates"
OUTPUT_HTML = ROOT / "index.html"


# ---------------------------------------------------------------------------
# Загрузка данных
# ---------------------------------------------------------------------------

def load_from_csv(path: Path) -> pd.DataFrame:
    print(f"[load] Reading CSV: {path}")
    return pd.read_csv(path)


def load_from_gsheet(sheet_id: str, worksheet: str | None, creds_json: str) -> pd.DataFrame:
    """Читает Google Sheet через gspread + service account."""
    import gspread  # импортируем лениво, чтобы локальный режим работал без зависимости
    from google.oauth2.service_account import Credentials

    print(f"[load] Reading Google Sheet id={sheet_id} worksheet={worksheet or '(first)'}")
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets.readonly",
        "https://www.googleapis.com/auth/drive.readonly",
    ]
    info = json.loads(creds_json)
    creds = Credentials.from_service_account_info(info, scopes=scopes)
    gc = gspread.authorize(creds)
    sh = gc.open_by_key(sheet_id)
    ws = sh.worksheet(worksheet) if worksheet else sh.get_worksheet(0)
    rows = ws.get_all_records()
    if not rows:
        raise RuntimeError("Sheet вернул 0 строк — проверь доступ Service Account")
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Подготовка данных
# ---------------------------------------------------------------------------

def clean(df: pd.DataFrame) -> pd.DataFrame:
    """Приводит типы и нормализует названия колонок Superstore-датасета."""
    df = df.copy()
    df.columns = [c.strip() for c in df.columns]

    # Гибкий парсер дат — Superstore встречается и в M/D/YYYY, и в YYYY-MM-DD
    for col in ("Order Date", "Ship Date"):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce", dayfirst=False)
            # если получилось много NaT — пробуем dayfirst
            if df[col].isna().mean() > 0.3:
                df[col] = pd.to_datetime(df[col], errors="coerce", dayfirst=True)

    for col in ("Sales", "Profit", "Discount", "Quantity"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["Order Date", "Sales"])
    return df


# ---------------------------------------------------------------------------
# Метрики
# ---------------------------------------------------------------------------

def fmt_currency(x: float) -> str:
    return f"${x:,.0f}"


def fmt_pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def compute_kpis(df: pd.DataFrame) -> list[dict]:
    """KPI-карточки: текущий период (последние 12 мес) vs предыдущий 12 мес."""
    if df.empty:
        return []

    max_d = df["Order Date"].max()
    cur_start = max_d - pd.DateOffset(months=12)
    prev_start = cur_start - pd.DateOffset(months=12)

    cur = df[df["Order Date"] > cur_start]
    prev = df[(df["Order Date"] > prev_start) & (df["Order Date"] <= cur_start)]

    def metrics(d):
        return {
            "sales": d["Sales"].sum(),
            "profit": d["Profit"].sum() if "Profit" in d.columns else 0.0,
            "orders": d["Order ID"].nunique() if "Order ID" in d.columns else len(d),
            "aov": d["Sales"].sum() / max(d["Order ID"].nunique(), 1) if "Order ID" in d.columns else 0.0,
        }

    c, p = metrics(cur), metrics(prev)

    def delta(a, b):
        if not b:
            return None
        return (a - b) / b

    margin_c = c["profit"] / c["sales"] if c["sales"] else 0
    margin_p = p["profit"] / p["sales"] if p["sales"] else 0

    return [
        {"label": "Total Sales (12m)", "value": fmt_currency(c["sales"]), "delta": delta(c["sales"], p["sales"])},
        {"label": "Total Profit (12m)", "value": fmt_currency(c["profit"]), "delta": delta(c["profit"], p["profit"])},
        {"label": "Profit Margin", "value": fmt_pct(margin_c), "delta": (margin_c - margin_p) if margin_p else None, "delta_is_abs": True},
        {"label": "Orders (12m)", "value": f"{c['orders']:,}", "delta": delta(c["orders"], p["orders"])},
        {"label": "Avg Order Value", "value": fmt_currency(c["aov"]), "delta": delta(c["aov"], p["aov"])},
    ]


def monthly_trend(df: pd.DataFrame) -> dict:
    """Sales и Profit по месяцам — последние 24 месяца."""
    g = (
        df.set_index("Order Date")
          .resample("MS")[["Sales", "Profit"]]
          .sum()
          .tail(24)
          .round(2)
    )
    return {
        "labels": [d.strftime("%b %Y") for d in g.index],
        "sales": g["Sales"].tolist(),
        "profit": g["Profit"].tolist() if "Profit" in g.columns else [],
    }


def by_dimension(df: pd.DataFrame, col: str, top: int = 10) -> dict:
    if col not in df.columns:
        return {"labels": [], "sales": [], "profit": []}
    g = df.groupby(col).agg(Sales=("Sales", "sum"), Profit=("Profit", "sum")).sort_values("Sales", ascending=False).head(top)
    return {
        "labels": g.index.tolist(),
        "sales": [round(x, 2) for x in g["Sales"].tolist()],
        "profit": [round(x, 2) for x in g["Profit"].tolist()],
    }


def detail_table(df: pd.DataFrame, n: int = 50) -> list[dict]:
    """Таблица: топ-N заказов по выручке."""
    if "Order ID" not in df.columns:
        return []
    g = (
        df.groupby("Order ID")
          .agg(Date=("Order Date", "max"),
               Customer=("Customer Name", "first") if "Customer Name" in df.columns else ("Order ID", "first"),
               Region=("Region", "first") if "Region" in df.columns else ("Order ID", "first"),
               Category=("Category", lambda s: ", ".join(sorted(set(s)))) if "Category" in df.columns else ("Order ID", "first"),
               Sales=("Sales", "sum"),
               Profit=("Profit", "sum"))
          .sort_values("Sales", ascending=False)
          .head(n)
          .reset_index()
    )
    rows = []
    for _, r in g.iterrows():
        rows.append({
            "order_id": r["Order ID"],
            "date": r["Date"].strftime("%Y-%m-%d") if pd.notna(r["Date"]) else "",
            "customer": str(r["Customer"]),
            "region": str(r["Region"]),
            "category": str(r["Category"]),
            "sales": round(float(r["Sales"]), 2),
            "profit": round(float(r["Profit"]), 2),
        })
    return rows


# ---------------------------------------------------------------------------
# Рендер
# ---------------------------------------------------------------------------

def render(payload: dict) -> str:
    env = Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        autoescape=select_autoescape(["html"]),
    )
    tpl = env.get_template("dashboard.html.j2")
    return tpl.render(**payload)


def build(df: pd.DataFrame) -> str:
    df = clean(df)
    payload = {
        "generated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        "row_count": len(df),
        "date_min": df["Order Date"].min().strftime("%Y-%m-%d"),
        "date_max": df["Order Date"].max().strftime("%Y-%m-%d"),
        "kpis": compute_kpis(df),
        "trend": monthly_trend(df),
        "by_category": by_dimension(df, "Category"),
        "by_subcategory": by_dimension(df, "Sub-Category", top=10),
        "by_region": by_dimension(df, "Region"),
        "by_segment": by_dimension(df, "Segment"),
        "by_state": by_dimension(df, "State/Province", top=10),
        "by_shipmode": by_dimension(df, "Ship Mode"),
        "table": detail_table(df, n=50),
    }
    # Чарты передаём в шаблон в виде JSON-строк, чтобы ничего не ломалось при экранировании
    payload["payload_json"] = json.dumps({
        "trend": payload["trend"],
        "by_category": payload["by_category"],
        "by_subcategory": payload["by_subcategory"],
        "by_region": payload["by_region"],
        "by_segment": payload["by_segment"],
        "by_state": payload["by_state"],
        "by_shipmode": payload["by_shipmode"],
    })
    return render(payload)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", help="Локальный CSV вместо Google Sheets (для теста)")
    ap.add_argument("--sheet-id", default=os.getenv("SHEET_ID"), help="Google Sheet ID")
    ap.add_argument("--worksheet", default=os.getenv("SHEET_WORKSHEET"), help="Имя листа (по умолчанию первый)")
    args = ap.parse_args()

    if args.csv:
        df = load_from_csv(Path(args.csv))
    else:
        creds = os.getenv("GOOGLE_CREDENTIALS_JSON")
        if not (creds and args.sheet_id):
            print("ERROR: для Google Sheets нужны env GOOGLE_CREDENTIALS_JSON и SHEET_ID (или ключ --csv)", file=sys.stderr)
            return 2
        df = load_from_gsheet(args.sheet_id, args.worksheet, creds)

    html = build(df)
    OUTPUT_HTML.write_text(html, encoding="utf-8")
    print(f"[ok] wrote {OUTPUT_HTML} ({len(html):,} chars)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
