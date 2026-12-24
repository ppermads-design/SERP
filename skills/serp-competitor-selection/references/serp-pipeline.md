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

## Что в `out/competitors.json`

`{meta, candidates}`:

- `meta.source` — например `auto(xmlriver_yandex)`; `meta.engine`; `meta.is_demo` — обязательно
  проверить, что `false`; `meta.depth`; `meta.min_competitors`; `meta.selection {min,max}`;
  `meta.regions[{id,name,lr}]`; `meta.queries[]`; `meta.fetch_failed[]`.
- `meta.counts` — `raw_results`, `excluded_urls`, `excluded_summary_items`, `candidates`.
- `meta.engines` — сколько позиций дал каждый движок (`{"yandex": 156}`).
- бюджета обращений в `meta` нет — он только в stdout прогона.
- `candidates[]` — `domain`, `best_url`, `query_urls`, `avg_position`, `queries`, `regions`,
  `structure` (`separate` / `hub` / `homepage`), `score`.

Скоринг: регионы ×3, запросы ×1, близость к топу ×10, топ-3 ×2, структура «отдельные страницы» +6 (хаб +3).

## Выходные файлы

| Файл | Что это |
|---|---|
| `out/Подбор конкурентов · интерактивный выбор.html` | главный артефакт: фильтры, чекбоксы, кнопки экспорта, localStorage |
| `out/competitors.json` | те же данные машинно |
| `out/serp_raw.json` | сырая выдача до фильтра (с `engine` у позиции) |
| `out/excluded.json` | журнал исключённых посредников с причинами |
| `out/selection.md` / `.html` / `.json` | выгрузка выбранного набора |

Фильтр посредников — `config/blocklist.json`, 9 категорий (агрегаторы, карты, маркетплейсы,
платформы, реклама, скидки, медиа/UGC, гос, соцсети). Шортлист владельцу — только студии со
своим доменом и отдельной страницей услуги.

## Экспорт

```bash
python3 -m serp_pipeline export --data out/competitors.json \
  --select a.ru,b.ru,c.ru --out out        # или --select-file selection.txt
```

- `--select` нормализует: нижний регистр, срез `www.`, порядок сохраняется, дубли убираются.
- Неизвестные домены печатаются предупреждением и молча выпадают — сверять их с `candidates[].domain`
  до пуша, иначе в коммит уйдёт набор короче ожидаемого.
- Порог выбора 10–15 контролируется предупреждением, но экспорт вне диапазона выполняется.
- Ветку для выгрузки `selection.*` пушить отдельно от `main`.

## Doctor

`python3 -m serp_pipeline doctor` печатает: регионы с `lr`, число запросов, категории blocklist,
флаги `XMLRIVER_USER/KEY`, `YANDEX_API_KEY/FOLDER_ID`, лимит XMLRiver, глубину, доступные источники.
Это первая проверка перед любым прогоном: «не задан» на ключах делает живой сбор бессмысленным.
