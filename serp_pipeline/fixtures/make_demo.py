"""Генератор демо-фикстур: demo_serp.json + demo_pages.json.

Данные СИНТЕТИЧЕСКИЕ и предназначены только для офлайн-тестирования
пайплайна (source=demo). Домены вымышлены, позиции расставлены
детерминированно (seed), состав выдачи правдоподобен: в каждом регионе
есть как конкретные организации, так и типичные посредники (агрегаторы,
карты, площадки), которые пайплайн обязан отфильтровать.

Запуск: python3 -m serp_pipeline.fixtures.make_demo
"""
from __future__ import annotations

import json
import random
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent

REGIONS = ["brest", "minsk", "moscow", "spb"]

# Каждый регион: пул конкретных организаций (демо) — их должно хватить,
# чтобы после фильтрации осталось не менее 25 кандидатов суммарно.
ORGS = {
    "brest": [
        ("brestdesign.by", "Дизайн-студия «Брест Дизайн»", "separate"),
        ("atelier-polesye.by", "Ателье интерьера «Полесье»", "separate"),
        ("studio-brest.by", "Студия интерьера Brest Studio", "hub"),
        ("interier-brest.by", "Интерьер-бюро «Брест-Интерьер»", "separate"),
        ("remont-brest.by", "Студия ремонта и дизайна «Брест Ремонт»", "homepage"),
        ("belrest-interior.by", "БелРест Интерьер", "separate"),
    ],
    "minsk": [
        ("design-minsk.by", "Дизайн-студия Минск", "separate"),
        ("formastudio.by", "FORMA Studio — дизайн интерьера", "separate"),
        ("artinterior.by", "АртИнтерьер Минск", "separate"),
        ("lineastudio.by", "LINEA Studio", "hub"),
        ("domdesign.by", "ДомДизайн — студия интерьера", "separate"),
        ("remont-minsk.by", "Студия «Минск Ремонт Дизайн»", "homepage"),
        ("vernadsky-design.by", "Дизайн-бюро Внадского", "separate"),
        ("minsk-interier.by", "Минск Интерьер Проект", "separate"),
    ],
    "moscow": [
        ("design-moscow.ru", "Дизайн-студия Москва", "separate"),
        ("interior-studio.ru", "Interior Studio Moscow", "separate"),
        ("loftstudio.ru", "LOFT Studio — дизайн квартир", "separate"),
        ("center-design.ru", "Центр Дизайна Интерьера", "hub"),
        ("vanguard-design.ru", "Vanguard Design Studio", "separate"),
        ("remont-moscow.ru", "Студия ремонта и дизайна «Москва Ремонт»", "homepage"),
        ("kvartira-design.ru", "Дизайн-проект квартиры под ключ", "separate"),
        ("praktikum-design.ru", "Студия интерьерного дизайна «Практикум»", "separate"),
        ("grand-interior.ru", "Гранд Интерьер Москва", "separate"),
    ],
    "spb": [
        ("spdesign.ru", "SPb Design Studio", "separate"),
        ("neva-studio.ru", "Невская Студия Интерьера", "separate"),
        ("interior-spb.ru", "Интерьер Санкт-Петербурга", "hub"),
        ("remont-spb.ru", "Студия «СПб Ремонт Дизайн»", "homepage"),
        ("grandinterior.ru", "ГрандИнтерьер Петербург", "separate"),
        ("palace-design.ru", "Palace Design — студия интерьера", "separate"),
        ("sever-design.ru", "Север Дизайн Бюро", "separate"),
        ("granit-interior.by", "Гранит Интерьер СПб", "separate"),
    ],
}

# Федеральный бренд — встречается во всех регионах (демонстрирует мультирегион).
FEDERAL = ("styleme.ru", "Студия дизайна StyleMe (федеральная)", "separate")

# Типичные посредники, которые ДОЛЖНЫ быть отфильтрованы.
MIDDLEMEN = {
    "brest": [("yell.by", "Жёлтые страницы Брест"), ("2gis.by", "2ГИС Брест"),
              ("kufar.by", "Куфар доска объявлений"), ("yandex.ru", "Яндекс Карты")],
    "minsk": [("yell.by", "Жёлтые страницы Минск"), ("2gis.by", "2ГИС Минск"),
              ("onliner.by", "Onliner (медиа/доска)"), ("yandex.ru", "Яндекс Карты"),
              ("youla.by", "Youla услуги")],
    "moscow": [("avito.ru", "Авито Услуги"), ("profi.ru", "Профи.ру"),
               ("yell.ru", "Жёлтые страницы Москва"), ("cian.ru", "ЦИАН"),
               ("market.yandex.ru", "Яндекс Маркет"), ("dzen.ru", "Дзен"),
               ("biglion.ru", "Biglion скидки"), ("tiu.ru", "Тиу каталог")],
    "spb": [("avito.ru", "Авито Услуги СПб"), ("yell.ru", "Жёлтые страницы СПб"),
            ("2gis.ru", "2ГИС Санкт-Петербург"), ("yandex.ru", "Яндекс Карты"),
            ("remontnik.ru", "Ремонтник посредник"), ("youtube.com", "YouTube")],
}

QUERIES = [
    "дизайн студия интерьера",
    "дизайн-студия интерьера",
    "заказать дизайн проект квартиры",
    "дизайн интерьера квартир под ключ",
    "студия дизайна интерьера заказать",
    "проект интерьера квартиры цена",
    "интерьерное проектирование на заказ",
    "сделать дизайн проект квартиры",
]

DEEP_PATHS = ["/dizajn-interera", "/dizajn-proekt-kvartiry", "/uslugi/dizajn",
              "/dizajn-kvartiry", "/portfolio", "/ceny", "/uslugi", "/proekty"]


def _url(domain: str, path: str, city_slug: str) -> str:
    if path == "/":
        return f"https://{domain}/"
    return f"https://{domain}/{city_slug}{path}" if False else f"https://{domain}{path}"


def build() -> tuple[dict, dict]:
    rng = random.Random(20261221)
    results = []
    pages: dict[str, dict] = {}

    seen_domains: set[str] = set()

    def add_org(region: str, domain: str, title: str, structure: str, q_idx: int) -> str:
        """Добавить организацию в выдачу региона; вернуть URL."""
        if structure == "homepage":
            path = "/"
        elif structure == "hub":
            path = "/uslugi" if q_idx % 2 == 0 else "/portfolio"
        else:
            path = DEEP_PATHS[q_idx % len(DEEP_PATHS)]
        url = _url(domain, path, region)
        if domain not in pages:
            pages[domain] = {
                "structure": structure,
                "title": f"{title} — заказать дизайн проект",
                "h1": title,
                "note": "",
                "sample_urls": [],
            }
        if url not in pages[domain]["sample_urls"] and len(pages[domain]["sample_urls"]) < 6:
            pages[domain]["sample_urls"].append(url)
        return url

    for r_idx, region in enumerate(REGIONS):
        orgs = list(ORGS[region])
        mid = list(MIDDLEMEN[region])
        # федеральный бренд тоже встречается в этом регионе
        orgs_with_federal = orgs + [FEDERAL]

        for q_idx, query in enumerate(QUERIES):
            # ротируем порядок, чтобы позиции были правдоподобными
            pool = orgs_with_federal[:]
            rng.shuffle(pool)
            mids = mid[:]
            rng.shuffle(mids)

            # позиции: 1..depth; часть позиций занимают посредники (как в реальности)
            depth = 20
            slots: list[tuple[str, str, str] | None] = [None] * depth  # (kind, domain, title)
            # расставляем: органика вперемешку, посредники занимают ~35% топа
            mid_positions = set(rng.sample(range(1, depth + 1), k=max(3, depth // 3)))
            org_i, mid_i = 0, 0
            for pos in range(1, depth + 1):
                if pos in mid_positions and mid_i < len(mids) * 3:
                    d, t = mids[mid_i % len(mids)]
                    mid_i += 1
                    slots[pos - 1] = ("mid", d, t)
                else:
                    d, t, _st = pool[org_i % len(pool)]
                    org_i += 1
                    slots[pos - 1] = ("org", d, t)

            for pos, slot in enumerate(slots, 1):
                if slot is None:
                    continue
                kind, domain, title = slot
                if kind == "org":
                    st = "homepage"
                    for rd, rt, rs in [(*o,) for o in ORGS[region]]:
                        if rd == domain:
                            st = rs
                            break
                    if domain == FEDERAL[0]:
                        st = FEDERAL[2]
                    url = add_org(region, domain, title, st, q_idx)
                else:
                    # посредник: главная или специфичный путь площадки
                    if domain == "yandex.ru":
                        url = f"https://yandex.ru/maps/?text={query.replace(' ', '+')}&lr="
                    elif domain == "market.yandex.ru":
                        url = "https://market.yandex.ru/search?text=" + query.replace(" ", "+")
                    elif domain == "dzen.ru":
                        url = "https://dzen.ru/search?text=" + query.replace(" ", "+")
                    elif domain in ("2gis.by", "2gis.ru"):
                        url = f"https://{domain}/search/{query.replace(' ', '%20')}"
                    elif domain == "yell.by" or domain == "yell.ru":
                        url = f"https://{domain}/search?query={query.replace(' ', '+')}"
                    elif domain == "onliner.by":
                        url = "https://onliner.by/sdcard?query=" + query.replace(" ", "+")
                    elif domain == "youtube.com":
                        url = "https://www.youtube.com/results?search_query=" + query.replace(" ", "+")
                    else:
                        url = f"https://{domain}/"
                results.append({
                    "query": query, "region": region, "position": pos,
                    "url": url, "title": title, "domain": domain,
                })
                seen_domains.add(domain)

    # Заполняем note для структуры
    notes = {
        "separate": "Демо: сайт создаёт отдельные посадочные страницы под запросы.",
        "hub": "Демо: контент собран в разделах-хабах.",
        "homepage": "Демо: всё размещено на главной странице.",
    }
    for d, info in pages.items():
        info["note"] = notes.get(info["structure"], "")

    serp = {
        "is_demo": True,
        "note": "Синтетические данные для офлайн-теста пайплайна. Не является живой выдачей.",
        "engine": "yandex",
        "regions": REGIONS,
        "queries": QUERIES,
        "results": results,
    }
    return serp, pages


def main() -> None:
    serp, pages = build()
    (OUT_DIR / "demo_serp.json").write_text(
        json.dumps(serp, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT_DIR / "demo_pages.json").write_text(
        json.dumps(pages, ensure_ascii=False, indent=1), encoding="utf-8")
    org_count = len(pages)
    print(f"demo_serp.json: {len(serp['results'])} позиций; "
          f"demo_pages.json: {org_count} доменов(организаций).")


if __name__ == "__main__":
    main()
