"""Загрузка конфигурации: pipeline.json, queries.txt, blocklist.json."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = REPO_ROOT / "config"


@dataclass
class Region:
    id: str
    name: str
    lr: int
    country: str = ""
    google_loc: int | None = None   # id Google-региона для XMLRiver (справочник xmlriver.com)


@dataclass
class Selection:
    min: int = 10
    max: int = 15


@dataclass
class PipelineConfig:
    engine: str = "yandex"
    regions: list[Region] = field(default_factory=list)
    depth: int = 20
    min_competitors: int = 25
    selection: Selection = field(default_factory=Selection)
    page_fetch: dict = field(default_factory=dict)
    direct: dict = field(default_factory=dict)
    xmlriver: dict = field(default_factory=dict)
    yandex_cloud: dict = field(default_factory=dict)
    queries: list[str] = field(default_factory=list)
    blocklist: dict = field(default_factory=dict)
    is_demo: bool = False

    def region_by_id(self, rid: str) -> Region | None:
        for r in self.regions:
            if r.id == rid:
                return r
        return None


def _read_queries(path: Path) -> list[str]:
    out: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def load_config(
    config_path: str | Path | None = None,
    queries_path: str | Path | None = None,
    blocklist_path: str | Path | None = None,
) -> PipelineConfig:
    cfg_file = Path(config_path) if config_path else CONFIG_DIR / "pipeline.json"
    q_file = Path(queries_path) if queries_path else CONFIG_DIR / "queries.txt"
    b_file = Path(blocklist_path) if blocklist_path else CONFIG_DIR / "blocklist.json"

    raw = json.loads(cfg_file.read_text(encoding="utf-8"))
    regions = [Region(**r) for r in raw.get("regions", [])]
    sel_raw = raw.get("selection", {})
    selection = Selection(min=int(sel_raw.get("min", 10)), max=int(sel_raw.get("max", 15)))

    queries = _read_queries(q_file) if q_file.exists() else []
    blocklist = json.loads(b_file.read_text(encoding="utf-8")) if b_file.exists() else {"categories": {}}

    return PipelineConfig(
        engine=raw.get("engine", "yandex"),
        regions=regions,
        depth=int(raw.get("depth", 20)),
        min_competitors=int(raw.get("min_competitors", 25)),
        selection=selection,
        page_fetch=raw.get("page_fetch", {}),
        direct=raw.get("direct", {}),
        xmlriver=raw.get("xmlriver", {}),
        yandex_cloud=raw.get("yandex_cloud", {}),
        queries=queries,
        blocklist=blocklist,
    )
