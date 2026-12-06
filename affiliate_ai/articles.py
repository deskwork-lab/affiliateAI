"""記事ファイル（Markdown + YAML frontmatter）の読み書き。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml


@dataclass
class Article:
    path: Path
    meta: Dict[str, Any]
    body: str

    @property
    def slug(self) -> str:
        return self.meta["slug"]

    @property
    def title(self) -> str:
        return self.meta["title"]

    @property
    def status(self) -> str:
        return self.meta.get("status", "draft")

    @property
    def published(self) -> bool:
        return self.status == "published"

    def save(self) -> None:
        self.path.write_text(dump(self.meta, self.body), encoding="utf-8")


def parse(text: str) -> Tuple[Dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    _, fm, body = text.split("---", 2)
    return yaml.safe_load(fm) or {}, body.lstrip("\n")


def dump(meta: Dict[str, Any], body: str) -> str:
    fm = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False, width=1000)
    return f"---\n{fm}---\n\n{body.strip()}\n"


def load_all(articles_dir: Path) -> List[Article]:
    out = []
    for p in sorted(articles_dir.glob("*.md")):
        meta, body = parse(p.read_text(encoding="utf-8"))
        if meta.get("slug") and meta.get("title"):
            out.append(Article(p, meta, body))
    # 新しい順
    out.sort(key=lambda a: (str(a.meta.get("date", "")), a.slug), reverse=True)
    return out
