# Setup: Google Sheets → GitHub Pages dashboard

Пошаговая инструкция, как поднять автообновляемый дашборд с нуля. Время на всё — ~25 минут.

## Что в итоге получится

- Google Sheet → раз в сутки GitHub Actions → Python собирает `index.html` → деплой на GitHub Pages.
- Полностью бесплатно (Google Sheets API — free tier, GitHub Actions — 2000 минут/мес для приватных репо и безлимит для публичных, GitHub Pages — бесплатно).

---

## 1. Создай репозиторий на GitHub

1. Скопируй содержимое этой папки в новый Git-репозиторий (любое имя, например `superstore-dashboard`).
2. Сделай его **публичным** — иначе GitHub Pages работают только на платных тарифах.
3. Запушь содержимое в ветку `main`.

```bash
git init
git add .
git commit -m "init: superstore dashboard"
git branch -M main
git remote add origin git@github.com:<your-user>/<repo>.git
git push -u origin main
```

## 2. Создай Service Account в Google Cloud

Service Account — это «робот», от имени которого workflow читает таблицу.

1. Открой https://console.cloud.google.com/ → создай новый проект (или используй существующий).
2. В нём: **APIs & Services → Library** → найди **Google Sheets API** → нажми **Enable**.
3. Затем найди **Google Drive API** → тоже **Enable** (нужен для `open_by_key`).
4. **APIs & Services → Credentials → Create Credentials → Service account**.
   - Имя: например `dashboard-reader`.
   - Роль можно не назначать (нам не нужны IAM-права в проекте, только доступ к конкретному файлу).
5. Открой созданный SA → вкладка **Keys → Add Key → Create new key → JSON**.
   - Скачается файл `something-abc123.json`. Это и есть креды.

## 3. Дай Service Account доступ к таблице

1. В JSON-файле найди поле `client_email` — это адрес вида `dashboard-reader@your-project.iam.gserviceaccount.com`.
2. Открой свою Google Sheet → **Share** → вставь этот email → роль **Viewer** → **Send**.

## 4. Добавь секреты в GitHub

В репозитории: **Settings → Secrets and variables → Actions → New repository secret**.

| Secret name | Значение |
| --- | --- |
| `GOOGLE_CREDENTIALS_JSON` | Содержимое JSON-файла **целиком** (открой текстовым редактором и скопируй всё). |
| `SHEET_ID` | ID таблицы из URL. Для `https://docs.google.com/spreadsheets/d/1MCBBWncBAkN3np-fkC-pcNKq7QteP7FdnDLqThfCxtQ/edit` это `1MCBBWncBAkN3np-fkC-pcNKq7QteP7FdnDLqThfCxtQ`. |
| `SHEET_WORKSHEET` | *(опционально)* имя листа, если нужен не первый. |

## 5. Включи GitHub Pages

**Settings → Pages → Build and deployment → Source: GitHub Actions**.

(Не выбирай «Deploy from a branch» — workflow деплоит через `actions/deploy-pages`.)

## 6. Запусти первую сборку вручную

**Actions → Build & deploy dashboard → Run workflow → Run workflow**.

Через ~1 минуту в логе увидишь ссылку вида `https://<your-user>.github.io/<repo>/`. Дашборд готов.

После этого workflow будет запускаться автоматически каждый день в 06:15 UTC. Расписание можно изменить в `.github/workflows/build-dashboard.yml` (строка `cron`).

---

## Локальная разработка

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Тест на mock-данных:
python scripts/generate_sample.py
python build_dashboard.py --csv sample_data/superstore_sample.csv

# Открой index.html в браузере
open index.html        # macOS
xdg-open index.html    # Linux
```

Чтобы проверить путь Google Sheets локально:

```bash
export GOOGLE_CREDENTIALS_JSON="$(cat path/to/service-account.json)"
export SHEET_ID="1MCBB...CxtQ"
python build_dashboard.py
```

---

## Структура проекта

```
superstore-dashboard/
├── build_dashboard.py            # основной скрипт
├── requirements.txt              # pandas, jinja2, gspread, google-auth
├── templates/
│   └── dashboard.html.j2         # Jinja2 шаблон + Chart.js + CSS
├── scripts/
│   └── generate_sample.py        # генератор mock CSV для локального теста
├── sample_data/
│   └── superstore_sample.csv     # 4000 синтетических строк
├── .github/workflows/
│   └── build-dashboard.yml       # ежедневная сборка + деплой на Pages
├── SETUP.md                      # этот файл
└── README.md
```

## Кастомизация

- **Метрики и дельты** — функции `compute_kpis`, `monthly_trend`, `by_dimension` в `build_dashboard.py`.
- **Дизайн** — все стили в `<style>` блоке `templates/dashboard.html.j2`. CSS-переменные сверху (`--bg`, `--accent`, `--positive` и т.д.) меняют тему за пару строк.
- **Графики** — функции `lineChart`, `barChart`, `donutChart` в том же шаблоне.
- **Расписание** — поле `cron` в workflow.

## Возможные проблемы

| Симптом | Причина / решение |
| --- | --- |
| `gspread.exceptions.SpreadsheetNotFound` | Service Account не добавлен в Share таблицы. |
| `googleapiclient ... 403 PERMISSION_DENIED` | Не включён Sheets или Drive API в Cloud проекте. |
| `Quota exceeded` | Слишком частые запуски. Free tier — 60 чтений/мин на проект. Для раз в сутки запас огромный. |
| Workflow зелёный, но Pages 404 | Settings → Pages → Source должен быть «GitHub Actions». |
| Графики пустые | Проверь, что названия колонок в Sheet совпадают с теми, что ждёт `clean()` в скрипте. |
