"""SNS 投稿文の生成と投稿スケジューリング（新着告知・過去記事の再紹介）。"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from .articles import Article, load_all
from .config import read_json, write_json
from .publishers import PublisherError, enabled_platforms, make_publishers

LIMITS = {"bluesky": 300, "threads": 500, "x": 280}

SOCIAL_SCHEMA = {
    "type": "object",
    "properties": {"bluesky": {"type": "string"}, "threads": {"type": "string"}, "x": {"type": "string"}},
    "required": ["bluesky", "threads", "x"],
    "additionalProperties": False,
}

SOCIAL_SYSTEM = """あなたは日本語の比較ブログのSNS運用担当です。記事への誘導投稿を書きます。

ルール:
- 本文だけを書く。URL・ハッシュタグ・「PR」表記は後から自動で付けるので書かない
- 宣伝臭を抑え、読者が「読む価値がある」と感じる具体的な情報（選び方のコツ、意外な事実、よくある失敗）を1つ入れる
- 実体験の捏造（使ってみた等）、誇大表現（最強・絶対・No.1）、健康効果の断定、煽りは禁止
- 絵文字は0〜2個まで
- 文字数: bluesky は200文字以内、threads は350文字以内（改行で読みやすく）、x は90文字以内"""

ANGLES = [
    "読者の悩みに共感する一文から始める",
    "選ぶときに見落としがちなポイントを1つ紹介する",
    "よくある買い物の失敗例を1つ挙げる",
    "価格帯ごとの違いを一言でまとめる",
    "読者に問いかける形で始める",
]


def x_weight(text: str) -> int:
    """X の文字数カウント（日本語などは2、URLは23）。"""
    import re
    total, pos = 0, 0
    for m in re.finditer(r"https?://\S+", text):
        total += sum(1 if ord(c) <= 0x10FF else 2 for c in text[pos:m.start()]) + 23
        pos = m.end()
    return total + sum(1 if ord(c) <= 0x10FF else 2 for c in text[pos:])


def _length(platform: str, text: str) -> int:
    return x_weight(text) if platform == "x" else len(text)


def finalize(platform: str, body: str, tail: str) -> str:
    """本文 + 表記/タグ/URL を結合し、上限を超える場合は本文を切り詰める。"""
    limit = LIMITS[platform]
    body = body.strip()
    text = f"{body}\n\n{tail}"
    while _length(platform, text) > limit and len(body) > 10:
        body = body[:-2].rstrip("、。 ") + "…"
        text = f"{body}\n\n{tail}"
    return text


class SocialLog:
    def __init__(self, path):
        self.path = path
        self.items: List[Dict[str, Any]] = read_json(path, [])

    def save(self) -> None:
        write_json(self.path, self.items)

    def add(self, platform: str, slug: str, mode: str, post_id: str, text: str) -> None:
        self.items.append({"at": datetime.now().isoformat(timespec="seconds"), "platform": platform,
                           "slug": slug, "mode": mode, "id": post_id, "text": text})

    def posted(self, slug: str, platform: str, mode: Optional[str] = None) -> bool:
        return any(x["slug"] == slug and x["platform"] == platform and (mode is None or x["mode"] == mode)
                   for x in self.items)

    def last_post(self, slug: str) -> Optional[datetime]:
        ts = [datetime.fromisoformat(x["at"]) for x in self.items if x["slug"] == slug]
        return max(ts) if ts else None

    def count(self, slug: str) -> int:
        return sum(1 for x in self.items if x["slug"] == slug)


class SocialManager:
    def __init__(self, settings, llm, dry_run: bool = False):
        self.s = settings
        self.llm = llm
        self.dry_run = dry_run or settings.ws.dry_run
        self.log = SocialLog(settings.ws.data_dir / "sns_log.json")
        self.publishers = {} if self.dry_run else make_publishers(settings)
        self.platforms = enabled_platforms(settings) if self.dry_run else list(self.publishers)

    def _url(self, a: Article, platform: str, mode: str) -> str:
        url = f"{self.s.base_url}/articles/{a.slug}/"
        if self.s.sns.get("utm", True):
            url += "?" + urlencode({"utm_source": platform, "utm_medium": "social", "utm_campaign": mode})
        return url

    def _compose(self, a: Article, mode: str, angle: str) -> Dict[str, str]:
        products = a.meta.get("products") or []
        user = f"""投稿の種類: {'新着記事の告知' if mode == 'announce' else '過去記事の再紹介'}
切り口: {angle}
記事タイトル: {a.title}
記事の概要: {a.meta.get('description', '')}
キーワード: {a.meta.get('keyword', '')}
紹介している商品数: {len(products)}
記事の冒頭:
{a.body[:1500]}"""
        return self.llm.json("social", SOCIAL_SYSTEM, user, SOCIAL_SCHEMA,
                             effort=self.s.llm.get("effort_light", "low"), title=a.title)

    def _publish(self, a: Article, mode: str, platforms: List[str]) -> List[Dict[str, str]]:
        if not platforms:
            return []
        angle = ANGLES[self.log.count(a.slug) % len(ANGLES)] if mode == "promote" else "新着記事として内容を端的に紹介する"
        bodies = self._compose(a, mode, angle)
        tag = self.s.sns.get("disclosure_tag", "#PR")
        hashtags = " ".join(self.s.sns.get("hashtags", []) or [])
        products = a.meta.get("products") or []
        image = next((p.get("image") for p in products if p.get("image")), "")
        results = []
        for pf in platforms:
            url = self._url(a, pf, mode)
            text = finalize(pf, bodies.get(pf, ""), f"{tag} {hashtags}".strip() + f"\n{url}")
            if self.dry_run:
                print(f"--- [{pf}] (dry-run) {_length(pf, text)}/{LIMITS[pf]} ---\n{text}\n")
                results.append({"platform": pf, "slug": a.slug, "status": "dry-run"})
                continue
            try:
                post_id = self.publishers[pf].post(text, link=url, title=a.title,
                                                   description=a.meta.get("description", ""), image=image)
            except PublisherError as e:
                print(f"⚠️ [{pf}] {e}")
                results.append({"platform": pf, "slug": a.slug, "status": f"error: {e}"})
                continue
            self.log.add(pf, a.slug, mode, post_id, text)
            self.log.save()
            print(f"✅ [{pf}] 投稿しました: {a.title}")
            results.append({"platform": pf, "slug": a.slug, "status": "posted"})
        return results

    def announce(self) -> List[Dict[str, str]]:
        """公開済みで未告知の新しい記事を告知する。"""
        if not self.s.sns.get("announce_new_articles", True):
            return []
        cutoff = (date.today() - timedelta(days=30)).isoformat()
        arts = [a for a in load_all(self.s.ws.articles_dir) if a.published and str(a.meta.get("date")) >= cutoff]
        results, done = [], 0
        for a in sorted(arts, key=lambda x: str(x.meta.get("date"))):
            pfs = [p for p in self.platforms if not self.log.posted(a.slug, p, "announce")]
            if not pfs:
                continue
            results += self._publish(a, "announce", pfs)
            done += 1
            if done >= int(self.s.sns.get("announce_max_per_run", 3)):
                break
        if not results:
            print("告知対象の新着記事はありません。")
        return results

    def promote(self) -> List[Dict[str, str]]:
        """しばらく紹介していない過去記事を1本選んで再紹介する。"""
        cfg = self.s.sns.get("promote", {}) or {}
        if not cfg.get("enabled", True):
            return []
        min_gap = timedelta(days=int(cfg.get("min_days_between_same_article", 14)))
        now = datetime.now()
        cands = []
        for a in load_all(self.s.ws.articles_dir):
            if not a.published:
                continue
            last = self.log.last_post(a.slug)
            if last is None or now - last >= min_gap:
                cands.append((last or datetime.min, a))
        if not cands:
            print("再紹介できる記事がありません（すべて最近投稿済み）。")
            return []
        cands.sort(key=lambda x: x[0])
        return self._publish(cands[0][1], "promote", self.platforms)
