"""記事の企画・執筆。

流れ: キーワード → 企画(JSON) → 商品データ取得 → 本文執筆(Markdown) → 表現チェック → 保存
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from . import compliance
from .articles import Article, load_all
from .products import fetch_products, find_offers
from .research import queue_for

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "slug": {"type": "string"},
        "description": {"type": "string"},
        "category": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "product_query": {"type": "string"},
        "search_intent": {"type": "string"},
        "outline": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "heading": {"type": "string"},
                    "points": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["heading", "points"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["title", "slug", "description", "category", "tags", "product_query", "search_intent", "outline"],
    "additionalProperties": False,
}

PLAN_SYSTEM = """あなたは日本語アフィリエイトサイトの編集長です。与えられたキーワードで検索する読者の意図を分析し、記事の企画を立てます。

- title: 32〜40文字程度。キーワードを自然に含め、具体的なベネフィットを示す。誇大表現（最強・絶対・No.1 等）は使わない。年を入れる場合は与えられた今日の日付の年を使う
- slug: 英小文字・数字・ハイフンのみ、3〜6語（例: monitor-arm-recommend）
- description: 80〜120文字のメタディスクリプション
- category: 指定カテゴリ名のいずれかを正確に
- tags: 3〜5個
- product_query: 楽天市場で商品検索するための短い検索語（1〜3語、商品カテゴリ名中心）
- search_intent: 読者が解決したいこと（1文）
- outline: H2見出しの構成。導入直後に「結論（先に要点）」、続けて「選び方」「おすすめ製品」「比較表」「よくある質問」「まとめ」を含める"""

ARTICLE_SYSTEM = """あなたは日本語アフィリエイトサイトの専門ライターです。読者の買い物の失敗を減らす、誠実で実用的な記事を書きます。

## 絶対に守るルール
1. 実体験を捏造しない。「実際に使ってみた」「私も愛用」など、筆者が試したかのような記述は禁止。根拠は「提供された商品データ（価格・レビュー評価・件数・説明文）」「一般的に知られている製品知識」「口コミの傾向」に限る
2. 商品データにない仕様・数値（重量・寸法・耐荷重など）を作らない。不明な点は「購入前に商品ページで確認を」と書く
3. 景品表示法・薬機法に配慮する。根拠のない最上級表現（最安・No.1・日本一・業界初）、断定（絶対・必ず・100%）、健康効果の断定（腰痛が治る等）、煽り（今だけ・残りわずか）を使わない
4. 価格は変動するため「記事作成時点で約〇〇円」のように書く
5. 各製品のメリットだけでなく注意点・向いていない人も書く

## 書式
- Markdown。H1（# ）は書かない。見出しは ## と ### を使う
- です・ます調。1段落は2〜4文。スマホで読みやすく
- 製品を紹介する位置に、その製品の番号のマーカー [[product:N]] を単独の行で置く（商品カードに置き換わる）
- 比較表を入れる位置に [[compare]] を単独の行で置く（自動生成される）
- 関連サービスの紹介枠を入れる場合は [[offer:ID]] を単独の行で置く（提供されたIDのみ）
- 広告表記・免責文は自動で挿入されるので書かない
- 最後は「まとめ」で、読者が次に取るべき行動を示して終える"""


def _slugify(s: str) -> str:
    s = re.sub(r"[^a-z0-9-]+", "-", s.lower()).strip("-")
    return re.sub(r"-{2,}", "-", s)[:60]


def _unique_slug(settings, slug: str) -> str:
    slug = _slugify(slug) or f"article-{datetime.now():%Y%m%d%H%M}"
    taken = {a.slug for a in load_all(settings.ws.articles_dir)}
    cand, i = slug, 2
    while cand in taken:
        cand, i = f"{slug}-{i}", i + 1
    return cand


def _products_brief(products) -> str:
    rows = []
    for i, p in enumerate(products, 1):
        rows.append(json.dumps({
            "番号": i, "商品名": p.name, "価格(円)": p.price, "レビュー平均": p.review_average,
            "レビュー件数": p.review_count, "ショップ": p.shop, "説明文抜粋": p.caption,
        }, ensure_ascii=False))
    return "\n".join(rows) or "(商品データなし。特定商品を推さず、選び方中心の記事にしてください。[[product:N]] は使わない)"


def _clean_body(body: str, n_products: int, offer_ids: List[str]) -> str:
    body = re.sub(r"^#\s.*\n", "", body, flags=re.M)               # H1 を除去
    body = re.sub(r"^```(?:markdown)?\s*\n|\n```\s*$", "", body)    # コードフェンスで囲まれた場合

    def fix_product(m):
        return m.group(0) if 1 <= int(m.group(1)) <= n_products else ""

    def fix_offer(m):
        return m.group(0) if m.group(1) in offer_ids else ""

    body = re.sub(r"\[\[product:(\d+)\]\]", fix_product, body)
    body = re.sub(r"\[\[offer:([\w-]+)\]\]", fix_offer, body)
    return body.strip()


def write_article(settings, llm, keyword_entry: Dict[str, Any], status: str) -> Tuple[Article, List[Dict[str, str]]]:
    keyword = keyword_entry["keyword"]
    cats = [c["name"] for c in settings.categories]
    today = date.today().isoformat()
    light, heavy = settings.llm.get("effort_light", "low"), settings.llm.get("effort_article", "high")

    # 1) 企画
    plan_user = f"""今日の日付: {today}
サイトのテーマ: {settings.niche.get('theme')}
想定読者: {settings.niche.get('audience')}
カテゴリ候補: {', '.join(cats)}（推奨: {keyword_entry.get('category') or '任意'}）
キーワード: {keyword}"""
    plan = llm.json("plan", PLAN_SYSTEM, plan_user, PLAN_SCHEMA, effort=light,
                    keyword=keyword, categories=cats, slug_hint=_slugify(keyword) or None)
    if plan.get("category") not in cats:
        plan["category"] = keyword_entry.get("category") or (cats[0] if cats else "その他")

    # 2) 商品データ
    n = int(settings.content.get("products_per_article", 5))
    products = fetch_products(settings, plan["product_query"], n)
    if not products and plan["product_query"] != keyword:
        products = fetch_products(settings, keyword, n)
    offers = find_offers(settings, " ".join([keyword, plan["title"], *plan.get("tags", [])]))
    offer_ids = [o["id"] for o in offers]

    # 3) 本文
    offers_brief = "\n".join(f"- ID: {o['id']} / {o['name']}: {o.get('description', '')}" for o in offers) or "(なし)"
    article_user = f"""今日の日付: {today}
サイト名: {settings.site.get('name')}
想定読者: {settings.niche.get('audience')}
キーワード: {keyword}
目標文字数: 約{settings.content.get('target_chars', 5000)}文字

# 企画
{json.dumps(plan, ensure_ascii=False, indent=2)}

# 紹介する商品データ（楽天市場・{today}時点）
{_products_brief(products)}

# 紹介できる関連サービス（記事内容に合う場合のみ使う）
{offers_brief}

上の企画とルールに従って、記事本文（Markdown）だけを出力してください。"""
    body = llm.text("article", ARTICLE_SYSTEM, article_user, effort=heavy,
                    plan=plan, n_products=len(products), offer_ids=offer_ids)
    body = _clean_body(body, len(products), offer_ids)

    # 4) 表現チェック
    findings = compliance.check(plan["title"] + "\n" + body)

    slug = _unique_slug(settings, plan["slug"])
    meta: Dict[str, Any] = {
        "title": plan["title"],
        "slug": slug,
        "description": plan["description"],
        "keyword": keyword,
        "category": plan["category"],
        "category_slug": settings.category_slug(plan["category"]),
        "tags": plan.get("tags", [])[:5],
        "date": today,
        "updated": today,
        "status": status,
        "products": [p.to_dict() for p in products],
        "offers": offer_ids,
        "review_notes": [f"L{f['line']}「{f['match']}」{f['message']}" for f in findings],
    }
    article = Article(settings.ws.articles_dir / f"{slug}.md", meta, body)
    article.save()
    return article, findings


def write_next(settings, llm, count: int, status: str, keyword: Optional[str] = None) -> List[Tuple[Article, list]]:
    q = queue_for(settings)
    if keyword:
        if not q.find(keyword):
            q.add(keyword, priority=5, reason="manual")
        targets = [q.find(keyword)]
    else:
        targets = q.queued()[:count]
    results = []
    for entry in targets:
        print(f"✍️  執筆中: {entry['keyword']}")
        try:
            art, findings = write_article(settings, llm, entry, status)
        except Exception as e:  # 1記事の失敗で全体を止めない
            print(f"   ⚠️ 失敗: {e}")
            q.mark(entry["keyword"], "failed")
            q.save()
            continue
        q.mark(entry["keyword"], "written", art.slug)
        q.save()
        print(f"   ✅ {art.path.name}（商品 {len(art.meta['products'])} 件 / 要確認表現 {len(findings)} 件）")
        results.append((art, findings))
    return results
