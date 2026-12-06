"""キーワード調査とキーワードキューの管理。"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List

from .config import read_json, write_json

INTENTS = ["comparison", "best", "howto", "review", "problem"]

RESEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "keywords": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string"},
                    "intent": {"type": "string", "enum": INTENTS},
                    "category": {"type": "string"},
                    "priority": {"type": "integer"},
                    "reason": {"type": "string"},
                },
                "required": ["keyword", "intent", "category", "priority", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["keywords"],
    "additionalProperties": False,
}

RESEARCH_SYSTEM = """あなたは日本語アフィリエイトサイトのSEO編集者です。
購買意欲が高く、個人ブログでも上位表示を狙える「ロングテールキーワード」を提案します。

方針:
- 「〇〇 おすすめ」「〇〇 比較」「〇〇 選び方」「〇〇 △△向け」など、商品購入の直前に検索される語を優先する
- ビッグキーワード単体（例:「モニター」）は避け、2〜4語の組み合わせにする
- 楽天市場やAmazonで実際に販売されている物理的な商品カテゴリに結びつくものにする
- 指定された「扱わないテーマ」に該当するものは出さない
- 既存キーワードと検索意図が重複するもの（語順違い・表記ゆれ）は出さない
- priority は 1〜5（5が最優先）。購買意欲の強さ × 競合の弱さで判断する
- category は指定されたカテゴリ名のいずれかを正確に使う"""


def _norm(s: str) -> str:
    return re.sub(r"[\s　]+", "", s).lower()


class KeywordQueue:
    def __init__(self, path):
        self.path = path
        self.items: List[Dict[str, Any]] = read_json(path, [])

    def save(self) -> None:
        write_json(self.path, self.items)

    def known(self) -> set:
        return {_norm(x["keyword"]) for x in self.items}

    def add(self, keyword: str, category: str = "", intent: str = "best",
            priority: int = 3, reason: str = "") -> bool:
        if _norm(keyword) in self.known():
            return False
        self.items.append({
            "keyword": keyword.strip(), "category": category, "intent": intent,
            "priority": max(1, min(5, int(priority))), "reason": reason,
            "status": "queued", "added": date.today().isoformat(), "article": None,
        })
        return True

    def queued(self) -> List[Dict[str, Any]]:
        q = [x for x in self.items if x["status"] == "queued"]
        return sorted(q, key=lambda x: (-x["priority"], x["added"]))

    def find(self, keyword: str):
        for x in self.items:
            if _norm(x["keyword"]) == _norm(keyword):
                return x
        return None

    def mark(self, keyword: str, status: str, article: str = None) -> None:
        x = self.find(keyword)
        if x:
            x["status"] = status
            if article:
                x["article"] = article


def queue_for(settings) -> KeywordQueue:
    return KeywordQueue(settings.ws.data_dir / "keywords.json")


def research(settings, llm, n: int) -> List[str]:
    """AIにキーワード候補を出させてキューに追加する。追加されたキーワードを返す。"""
    q = queue_for(settings)
    # 初回はシードキーワードをそのまま投入
    added: List[str] = []
    cats = [c["name"] for c in settings.categories]
    for kw in settings.niche.get("seed_keywords", []):
        if q.add(kw, category="", priority=4, reason="seed"):
            added.append(kw)

    existing = [x["keyword"] for x in q.items][-150:]
    user = f"""# サイト情報
- テーマ: {settings.niche.get('theme')}
- 想定読者: {settings.niche.get('audience')}
- カテゴリ（category にはこの中から1つ）: {', '.join(cats)}
- 扱わないテーマ: {' / '.join(settings.niche.get('avoid_topics', []))}

# 既存キーワード（重複禁止）
{chr(10).join('- ' + k for k in existing) or '- (なし)'}

# 依頼
新しいキーワード候補を {n} 個提案してください。"""
    data = llm.json("research", RESEARCH_SYSTEM, user, RESEARCH_SCHEMA,
                    effort=settings.llm.get("effort_light", "low"),
                    n=n, seeds=settings.niche.get("seed_keywords", []), categories=cats)
    for k in data.get("keywords", []):
        cat = k.get("category") if k.get("category") in cats else ""
        if q.add(k["keyword"], cat, k.get("intent", "best"), k.get("priority", 3), k.get("reason", "")):
            added.append(k["keyword"])
    q.save()
    return added
