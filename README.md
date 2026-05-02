# Superstore Dashboard

Бесплатная замена Tableau: **Google Sheets → GitHub Actions (раз в день) → Python → GitHub Pages**.

- KPI-карточки с дельтами к прошлому периоду
- Тренды Sales / Profit по месяцам
- Срезы по Category, Sub-Category, Region, Segment, State, Ship Mode
- Сортируемая таблица топ-50 заказов
- Минималистичный светлый дизайн

## Quick start

См. [SETUP.md](SETUP.md) — пошаговая инструкция от Google Cloud до публикации на Pages (~25 минут).

## Локальный запуск

```bash
pip install -r requirements.txt
python scripts/generate_sample.py
python build_dashboard.py --csv sample_data/superstore_sample.csv
open index.html
```

## Стек

- **pandas** — агрегации
- **Jinja2** — рендер HTML
- **Chart.js 4** — графики (через CDN, без сборки)
- **gspread + google-auth** — чтение Google Sheets
- **GitHub Actions + Pages** — расписание и хостинг
