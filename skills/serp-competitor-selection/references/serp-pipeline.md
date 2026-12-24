# Устройство пайплайна SERP

## Источники выдачи (`--source`)

| Источник | Что делает | Когда |
|---|---|---|
| `auto` | Яндекс, провалы (капча/блок) добирает Google | по умолчанию для живого сбора |
| `xmlriver [--engine yandex\|google]` | платный API, настоящая региональность `lr`/`loc` | нужна строгая городская точность |
| `direct` / `google_direct` | прямой парсинг без ключей | только как проба; часто 0 позиций |
| `yandex_cloud` | официальный API (`YANDEX_API_KEY`, `YANDEX_FOLDER_ID`) | альтернатива XMLRiver |
| `demo` | офлайн-фикстуры чужой ниши | только тесты интерфейса |

Жёсткий потолок `config/pipeline.json` → `xmlriver.max_requests` = 50 обращений на прогон
(≈1,25 ₽), переопределяется `--max-requests`, `0` — без лимита. Каждый HTTP-запрос, включая
ретраи, — одно обращение; недобранные запросы помечаются `budget_limit` в `fetch_failed`.

## Что в `competitors.json` папки темы

Файл лежит не в корне `out/`, а в `out/<дата>_<тема>/competitors.json`. Содержимое — `{meta, candidates}`:

- `meta.source` — например `auto(xmlriver_yandex)`; `meta.engine`; `meta.is_demo` — обязательно
  проверить, что `false`; `meta.depth`; `meta.min_competitors`; `meta.selection {min,max}`;
  `meta.regions[{id,name,lr}]`; `meta.queries[]`; `meta.fetch_failed[]`.
- `meta.counts` — `raw_results`, `excluded_urls`, `excluded_summary_items`, `candidates`.
- `meta.engines` — сколько позиций дал каждый движок (`{"yandex": 156}`).
- бюджета обращений в `meta` нет: он в `run.json` (`budget.used/limit/cost_rub`) и печатается
  в stdout прогона строкой «Бюджет XMLRiver: N/50».
- `candidates[]` — `domain`, `best_url`, `query_urls`, `region_queries`, `queries`, `regions`,
  `queries_count`, `best_pos`, `avg_pos`, `top3_count`, `structure` (`separate` / `hub` /
  `homepage`), `score`.

Скоринг: регионы ×3, запросы ×1, близость к топу ×10, топ-3 ×2, структура «отдельные страницы» +6 (хаб +3, неизвестно +1).

## Выходные файлы

Всё, кроме страниц, лежит в папке темы `out/<дата>_<тема>/`; страницы — вне репозитория.

| Файл | Что это |
|---|---|
| `out/<тема>/run.json` | паспорт прогона: кто, роль, тема, запросы, регионы, движки, бюджет, итоги |
| `out/<тема>/competitors.json` | кандидаты машинно (`{meta, candidates}`) |
| `out/<тема>/serp_raw.json` | сырая выдача до фильтра (с `engine` у позиции) |
| `out/<тема>/excluded.json` | журнал исключённых посредников с причинами |
| `out/<тема>/selection.md` / `.html` / `.json` | выгрузка выбранного набора |
| `out/<тема>/Подбор конкурентов · интерактивный выбор.html` | главный артефакт: фильтры, чекбоксы, кнопки экспорта, localStorage |
| `out/<тема>/pages.json` | сводка скачанного: домены, слова, статусы, путь к папке страниц |
| `out/<тема>/queries.txt` | копия запросов этого прогона (для повтора) |
| `out/index.md` | каталог тем, собирается командой `python3 -m serp_pipeline index --out out` |
| `H:/SERP-страницы/<дата>_<тема>/` | сами страницы (`.html` + `.md` + `index.json`) — вне git |

Фильтр посредников — `config/blocklist.json`, 10 категорий (агрегаторы, карты, маркетплейсы,
платформы, реклама, скидки, медиа/UGC, гос, соцсети, Яндекс — сервисы и зеркала). Шортлист
владельцу — только студии со своим доменом и отдельной страницей услуги.

## Экспорт

```bash
python3 -m serp_pipeline export --data out/<тема>/competitors.json \
  --select a.ru,b.ru,c.ru --out out/<тема>     # или --select-file selection.txt
```

- `--select` нормализует: нижний регистр, срез `www.`, порядок сохраняется, дубли убираются.
- Неизвестные домены печатаются предупреждением и молча выпадают — сверять их с `candidates[].domain`
  до пуша, иначе в коммит уйдёт набор короче ожидаемого.
- Порог выбора 10–15 контролируется предупреждением, но экспорт вне диапазона выполняется.
- Отдельной ветки для выгрузки нет: в репозитории одна ветка `main`, результаты темы пушим прямо в неё.

## Doctor

`python3 -m serp_pipeline doctor` печатает: регионы с `lr`, число запросов, категории blocklist,
флаги `XMLRIVER_USER/KEY`, `YANDEX_API_KEY/FOLDER_ID`, лимит XMLRiver, глубину, доступные источники.
Это первая проверка перед любым прогоном: «не задан» на ключах делает живой сбор бессмысленным.
