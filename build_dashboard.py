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


def _gsheet_client(creds_json: str):
    """Авторизация в gspread через сервис-аккаунт."""
    import gspread  # ленивый импорт для локального режима
    from google.oauth2.service_account import Credentials

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets.readonly",
        "https://www.googleapis.com/auth/drive.readonly",
    ]
    info = json.loads(creds_json)
    creds = Credentials.from_service_account_info(info, scopes=scopes)
    return gspread.authorize(creds)


def load_from_gsheet(sheet_id: str, worksheet: str | None, creds_json: str) -> pd.DataFrame:
    """Читает один лист Google Sheet (для совместимости со старым кодом)."""
    print(f"[load] Reading Google Sheet id={sheet_id} worksheet={worksheet or '(first)'}")
    gc = _gsheet_client(creds_json)
    sh = gc.open_by_key(sheet_id)
    ws = sh.worksheet(worksheet) if worksheet else sh.get_worksheet(0)
    rows = ws.get_all_records()
    if not rows:
        raise RuntimeError("Sheet вернул 0 строк — проверь доступ Service Account")
    return pd.DataFrame(rows)


def load_all_from_gsheet(sheet_id: str, creds_json: str) -> dict[str, pd.DataFrame]:
    """Читает все известные листы (Orders, Returns, People). Лист, которого нет, тихо пропускаем."""
    print(f"[load] Reading all worksheets from Google Sheet id={sheet_id}")
    gc = _gsheet_client(creds_json)
    sh = gc.open_by_key(sheet_id)

    sheets: dict[str, pd.DataFrame] = {}
    # Имена листов в нашем датасете именно такие. Если у пользователя другие — он подложит CSV.
    wanted = {"Orders": True, "Returns": False, "People": False}  # value=is_required
    available = {ws.title: ws for ws in sh.worksheets()}
    for name, required in wanted.items():
        ws = available.get(name)
        if ws is None:
            if required:
                # Fallback: первый лист считаем Orders
                if name == "Orders":
                    ws = sh.get_worksheet(0)
                    print(f"[load]   '{name}' не найден, беру первый лист: '{ws.title}'")
                else:
                    raise RuntimeError(f"Обязательный лист '{name}' не найден")
            else:
                print(f"[load]   '{name}' нет в таблице — пропускаю")
                continue
        rows = ws.get_all_records()
        sheets[name] = pd.DataFrame(rows)
        print(f"[load]   {name}: {len(sheets[name])} rows")

    if "Orders" not in sheets or sheets["Orders"].empty:
        raise RuntimeError("Orders пуст — проверь доступ Service Account")
    return sheets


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


def enrich(df: pd.DataFrame, returns_df: pd.DataFrame | None, people_df: pd.DataFrame | None) -> pd.DataFrame:
    """Добавляет к Orders колонки Returned (bool) и Regional Manager."""
    df = df.copy()

    # Returns: список Order ID + Returned=Yes/No. Делаем bool-колонку.
    if returns_df is not None and not returns_df.empty and "Order ID" in df.columns:
        r = returns_df.copy()
        r.columns = [c.strip() for c in r.columns]
        if "Order ID" in r.columns:
            returned_ids = set(r.loc[r.get("Returned", "Yes").astype(str).str.strip().str.lower() != "no", "Order ID"].astype(str))
            df["Returned"] = df["Order ID"].astype(str).isin(returned_ids)
        else:
            df["Returned"] = False
    else:
        df["Returned"] = False

    # People: справочник Region → Regional Manager
    if people_df is not None and not people_df.empty and "Region" in df.columns:
        p = people_df.copy()
        p.columns = [c.strip() for c in p.columns]
        if {"Region", "Regional Manager"}.issubset(p.columns):
            mapping = dict(zip(p["Region"].astype(str), p["Regional Manager"].astype(str)))
            df["Regional Manager"] = df["Region"].astype(str).map(mapping).fillna("—")
        else:
            df["Regional Manager"] = "—"
    else:
        df["Regional Manager"] = "—"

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
        has_orders = "Order ID" in d.columns
        unique_orders = d["Order ID"].nunique() if has_orders else len(d)
        if "Returned" in d.columns and has_orders:
            returned_orders = d.loc[d["Returned"] == True, "Order ID"].nunique()
            returned_sales = d.loc[d["Returned"] == True, "Sales"].sum()
        else:
            returned_orders = 0
            returned_sales = 0.0
        return {
            "sales": d["Sales"].sum(),
            "profit": d["Profit"].sum() if "Profit" in d.columns else 0.0,
            "orders": unique_orders,
            "aov": d["Sales"].sum() / max(unique_orders, 1),
            "returns_rate": returned_orders / max(unique_orders, 1),
            "returned_sales": returned_sales,
        }

    c, p = metrics(cur), metrics(prev)

    def delta(a, b):
        if not b:
            return None
        return (a - b) / b

    margin_c = c["profit"] / c["sales"] if c["sales"] else 0
    margin_p = p["profit"] / p["sales"] if p["sales"] else 0

    kpis = [
        {"label": "Total Sales (12m)", "value": fmt_currency(c["sales"]), "delta": delta(c["sales"], p["sales"])},
        {"label": "Total Profit (12m)", "value": fmt_currency(c["profit"]), "delta": delta(c["profit"], p["profit"])},
        {"label": "Profit Margin", "value": fmt_pct(margin_c), "delta": (margin_c - margin_p) if margin_p else None, "delta_is_abs": True},
        {"label": "Orders (12m)", "value": f"{c['orders']:,}", "delta": delta(c["orders"], p["orders"])},
        {"label": "Avg Order Value", "value": fmt_currency(c["aov"]), "delta": delta(c["aov"], p["aov"])},
    ]

    # Returns-метрики добавляем только если в данных вообще были возвраты в текущем периоде
    if c["returns_rate"] > 0 or p["returns_rate"] > 0:
        kpis.append({
            "label": "Returns Rate (12m)",
            "value": fmt_pct(c["returns_rate"]),
            "delta": (c["returns_rate"] - p["returns_rate"]) if p["returns_rate"] else None,
            "delta_is_abs": True,
            # для returns rate "вверх" — это плохо (больше возвратов), "вниз" — хорошо
            "delta_inverse": True,
        })
        kpis.append({
            "label": "Lost Revenue (12m)",
            "value": fmt_currency(c["returned_sales"]),
            "delta": delta(c["returned_sales"], p["returned_sales"]),
            "delta_inverse": True,
        })

    return kpis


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


def returns_by_dimension(df: pd.DataFrame, col: str, top: int = 10, min_orders: int = 10) -> dict:
    """Доля возвратов по измерению. Считаем в % от количества уникальных Order ID."""
    if col not in df.columns or "Returned" not in df.columns or "Order ID" not in df.columns:
        return {"labels": [], "rate": [], "returned": [], "total": []}
    # уникальный (col, Order ID, Returned) — заказ может быть в нескольких категориях,
    # для returns rate считаем заказ "возвращённым", если хоть одна строка Returned=True.
    per_order = (
        df.groupby([col, "Order ID"])["Returned"].max().reset_index()
    )
    g = per_order.groupby(col).agg(
        total=("Order ID", "nunique"),
        returned=("Returned", "sum"),
    )
    # отфильтруем категории с очень малым числом заказов, чтобы не было % шума
    g = g[g["total"] >= min_orders]
    g["rate"] = g["returned"] / g["total"]
    g = g.sort_values("rate", ascending=False).head(top)
    return {
        "labels": g.index.tolist(),
        "rate": [round(x * 100, 2) for x in g["rate"].tolist()],     # уже в %
        "returned": [int(x) for x in g["returned"].tolist()],
        "total": [int(x) for x in g["total"].tolist()],
    }


def detail_table(df: pd.DataFrame, n: int = 50) -> list[dict]:
    """Таблица: топ-N заказов по выручке."""
    if "Order ID" not in df.columns:
        return []

    agg_kwargs = {
        "Date": ("Order Date", "max"),
        "Sales": ("Sales", "sum"),
        "Profit": ("Profit", "sum"),
    }
    if "Customer Name" in df.columns:
        agg_kwargs["Customer"] = ("Customer Name", "first")
    if "Region" in df.columns:
        agg_kwargs["Region"] = ("Region", "first")
    if "Category" in df.columns:
        agg_kwargs["Category"] = ("Category", lambda s: ", ".join(sorted(set(s))))
    if "Returned" in df.columns:
        agg_kwargs["Returned"] = ("Returned", "max")

    g = (
        df.groupby("Order ID")
          .agg(**agg_kwargs)
          .sort_values("Sales", ascending=False)
          .head(n)
          .reset_index()
    )
    rows = []
    for _, r in g.iterrows():
        rows.append({
            "order_id": r["Order ID"],
            "date": r["Date"].strftime("%Y-%m-%d") if pd.notna(r["Date"]) else "",
            "customer": str(r["Customer"]) if "Customer" in g.columns else "",
            "region": str(r["Region"]) if "Region" in g.columns else "",
            "category": str(r["Category"]) if "Category" in g.columns else "",
            "sales": round(float(r["Sales"]), 2),
            "profit": round(float(r["Profit"]), 2),
            "returned": bool(r["Returned"]) if "Returned" in g.columns else False,
        })
    return rows


def manager_by_region(df: pd.DataFrame) -> dict[str, str]:
    """Маппинг Region → Regional Manager (берём первое непустое значение)."""
    if "Region" not in df.columns or "Regional Manager" not in df.columns:
        return {}
    g = df.groupby("Region")["Regional Manager"].first()
    return {str(r): str(m) for r, m in g.items() if m and m != "—"}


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


def build(df: pd.DataFrame, returns_df: pd.DataFrame | None = None, people_df: pd.DataFrame | None = None) -> str:
    df = clean(df)
    df = enrich(df, returns_df, people_df)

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
        "returns_by_category": returns_by_dimension(df, "Sub-Category", top=10, min_orders=20),
        "returns_by_region": returns_by_dimension(df, "Region", top=10, min_orders=10),
        "table": detail_table(df, n=50),
        "managers": manager_by_region(df),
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
        "returns_by_category": payload["returns_by_category"],
        "returns_by_region": payload["returns_by_region"],
        "managers": payload["managers"],
    })
    return render(payload)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", help="Локальный CSV (Orders) вместо Google Sheets (для теста)")
    ap.add_argument("--returns-csv", help="Локальный CSV с возвратами (опционально)")
    ap.add_argument("--people-csv", help="Локальный CSV со справочником менеджеров (опционально)")
    ap.add_argument("--sheet-id", default=os.getenv("SHEET_ID"), help="Google Sheet ID")
    ap.add_argument("--worksheet", default=os.getenv("SHEET_WORKSHEET"), help="Имя листа Orders (по умолчанию ищем 'Orders' или берём первый)")
    args = ap.parse_args()

    returns_df: pd.DataFrame | None = None
    people_df: pd.DataFrame | None = None

    if args.csv:
        df = load_from_csv(Path(args.csv))
        if args.returns_csv:
            returns_df = load_from_csv(Path(args.returns_csv))
        if args.people_csv:
            people_df = load_from_csv(Path(args.people_csv))
    else:
        creds = os.getenv("GOOGLE_CREDENTIALS_JSON")
        if not (creds and args.sheet_id):
            print("ERROR: для Google Sheets нужны env GOOGLE_CREDENTIALS_JSON и SHEET_ID (или ключ --csv)", file=sys.stderr)
            return 2
        sheets = load_all_from_gsheet(args.sheet_id, creds)
        df = sheets["Orders"]
        returns_df = sheets.get("Returns")
        people_df = sheets.get("People")

    html = build(df, returns_df=returns_df, people_df=people_df)
    OUTPUT_HTML.write_text(html, encoding="utf-8")
    print(f"[ok] wrote {OUTPUT_HTML} ({len(html):,} chars)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
