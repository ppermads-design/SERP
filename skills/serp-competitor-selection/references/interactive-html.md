# Интерактивный HTML выбора: устройство, правка, проверка

Файл генерируется шаблоном `serp_pipeline/render.py` (`build_interactive()` + `_TEMPLATE`) и
записывается `write_interactive(path, candidates, meta, excluded_sample)`. Правки — только
в шаблоне; сгенерированный `out/<дата>_<тема>/«Подбор конкурентов · интерактивный выбор.html»`
каждый `run` перезаписывает.

## Данные, на которых стоит интерфейс

| Поле кандидата | Что даёт в интерфейсе |
|---|---|
| `domain`, `title`, `score` | строка таблицы и сортировка |
| `best_url` | колонка «Страница в топе», строка `N.` в списке для чата, «Проверить самому» |
| `regions` (`rid → [позиции]`) | бейджи городов, сводка «Брест: поз. 1, 3, 4, 10» |
| `region_queries` (`rid → {запрос: {pos, url}}`) | колонки «Позиции по запросам по городам» |
| `queries`, `query_urls` | фолбэк, если матрицы городов нет (старые данные) |
| `sample_urls` | «Примеры страниц в выдаче» с номерами `N.1…N.6` и чекбоксами |
| `structure`, `structure_note` | бейдж и пояснение типа публикации |

`regions` — плоский список позиций по городу, сопоставить его с запросами нельзя. Для колонок по
городам нужна матрица `region_queries`; она заполняется в `aggregate.aggregate` и попадает в JSON
через `_cand_dict` в `__main__.py`. Добавляя новое поле карточки, править оба места.

## Состояние выбора в JS

- `SEL` — Set доменов, ключ localStorage `serp_sel`;
- `PAGES` — Set строк `"domain|url"` (отмеченные страницы), ключ `serp_pages`; отметка страницы
  автоматически добавляет домен в `SEL` (обратное неверно);
- `NUM` — `domain → номер строки` в текущей отфильтрованной таблице; используется в нумерации
  списка (`N.` / `N.M`), поэтому при смене сортировки или фильтра номера меняются вместе с таблицей;
- `openRows` — раскрытые карточки (не сохраняются).

Клик по `input[data-pg]` обрабатывается в обработчике `#tbody` ДО общего чекбокса строки
(`input[type=checkbox]` + `data-cb`), иначе страница не отметится.

## Формат списка для чата

`pickListText()` собирает:

```
Список выбранных доменов:
1. permanent-barishni.by/ceny
1.2 permanent-barishni.by/blog/hairstrokes
```

`N.` — `best_url` домена, `N.M` — отмеченные страницы из `sample_urls` (M — номер в примерах).
Строка не дублируется, если отмеченная страница совпадает с `best_url` (у такого пункта есть
подсказка). Схема, `www.` и хвостовой слэш убираются (`shortOf()`). Копирование: сначала
`document.execCommand('copy')` по жесту (работает на `file://`), затем Clipboard API, затем
выделение текста и подсказка «Нажмите Ctrl+C».

Этот же текст принимает шаг скачивания: `python3 -m serp_pipeline fetch-pages --list <файл|->`,
файлы получают имена `<домен>__<путь>.md` / `.html`.

## Пересборка HTML без нового сбора

Шаблон и данные лежат в одном репозитории (ветка одна — `main`), поэтому подтягивать ничего не нужно:

```bash
python3 - <<'PY'
import json, io
from pathlib import Path
from serp_pipeline import render
topic = Path('out/2026-12-24_волосковая-техника')          # папка своей темы
d = json.load(io.open(topic / 'competitors.json', encoding='utf-8'))
ex = json.load(io.open(topic / 'excluded.json', encoding='utf-8'))
sample = [{'url': e['url'], 'domain': e['domain'], 'label': e['label'],
           'query': e['query'], 'region': e['region'], 'position': e['position']} for e in ex[:200]]
render.write_interactive(topic / render.INTERACTIVE_NAME, d['candidates'], d['meta'], sample)
PY
python3 -m serp_pipeline index --out out     # обновить каталог тем
```

Новых обращений к XMLRiver не тратит. Если изменилась аггрегация (новые поля), сначала пересобрать
`competitors.json` из `serp_raw.json` и сверить баллы с прежними.

## Проверка в браузере (обязательна после правки шаблона)

1. Синтаксис: вырезать содержимое `<script>` в файл и прогнать `node --check`.
2. Открыть `file://` + `urllib.parse.quote(путь)` (кириллица и пробелы в имени).
3. **Почистить `localStorage`** перед тестом и перезагрузить: сохранённый выбор из прошлых прогонов
   даёт ложную картину («кликнул 5 строк — выбралось 2»).
4. Проверять числами: `document.querySelectorAll('tr.row').length`, число `.regcol`,
   `.pgnum`, и что текст поля совпадает со счётчиком «Выбрано: N».
5. Копирование проверять **настоящим кликом**: `cdp('Page.bringToFront')` +
   `cdp('Emulation.setFocusEmulationEnabled', enabled=True)` + `click_at_xy()` по
   `getBoundingClientRect()` кнопки. `element.click()` и клик в незафокусированном окне дают
   `execCommand` → `false` и «Document is not focused» — это артефакт проверки, не баг страницы.
   Содержимое буфера читать через `navigator.clipboard.readText()`; переводы строк при копировании
   из textarea приходят как `\r\n` — для чата это нормальные переносы.
