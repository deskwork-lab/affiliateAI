"""商品データの取得（楽天市場商品検索API）とアフィリエイトリンクの組み立て。"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

import requests


@dataclass
class Product:
    name: str
    price: Optional[int]
    url: str                      # アフィリエイトURL（取得できなければ通常URL）
    image: str = ""
    review_average: float = 0.0
    review_count: int = 0
    shop: str = ""
    source: str = "rakuten"
    item_code: str = ""
    caption: str = ""             # 商品説明の抜粋（AIに渡す根拠情報）
    fetched_at: str = field(default_factory=lambda: date.today().isoformat())
    amazon_url: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d.pop("caption", None)    # 記事ファイルには保存しない（長いため）
        return d


_BRACKETS = re.compile(r"[【\[［＜<][^】\]］＞>]{0,40}[】\]］＞>]")
_NOISE = re.compile(r"(?:楽天\d*位|送料無料|ポイント\d+倍|P\d+倍|クーポン(?:で|利用で)?\d*[%％]?(?:OFF)?|最大\d+[%％]OFF|あす楽|SALE|セール)", re.I)


def clean_name(name: str, limit: int = 70) -> str:
    """楽天の商品名から販促文言（【楽天1位】送料無料 など）を除いて読みやすくする。"""
    s = _BRACKETS.sub(" ", name)
    s = _NOISE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip(" 　/|")
    return (s[:limit] + "…") if len(s) > limit else s


class RakutenClient:
    def __init__(self, cfg: Dict[str, Any], app_id: str, access_key: str,
                 affiliate_id: Optional[str], referer: str):
        self.cfg = cfg
        self.app_id = app_id
        self.access_key = access_key
        self.affiliate_id = affiliate_id
        self.referer = referer.rstrip("/") + "/"
        self._last_call = 0.0

    def _get(self, params: Dict[str, Any]) -> Dict[str, Any]:
        # 楽天APIは 1リクエスト/秒 程度に抑える
        wait = 1.1 - (time.time() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        base = {"applicationId": self.app_id, "accessKey": self.access_key, "format": "json", "formatVersion": 2}
        if self.affiliate_id:
            base["affiliateId"] = self.affiliate_id
        base.update(params)
        for attempt in range(3):
            self._last_call = time.time()
            r = requests.get(self.cfg["endpoint"], params=base, timeout=20,
                             headers={"Referer": self.referer, "User-Agent": "affiliateAI/0.1"})
            if r.status_code == 429:
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code in (400, 401, 403):
                raise RuntimeError(
                    f"楽天API エラー {r.status_code}: {r.text[:200]}\n"
                    "→ applicationId / accessKey と、アプリ設定の許可サイト（Referer）を確認してください。")
            r.raise_for_status()
            return r.json()
        raise RuntimeError("楽天API のレート制限が続いています。")

    @staticmethod
    def _parse(raw: Dict[str, Any]) -> Product:
        it = raw.get("Item", raw)   # formatVersion 1/2 両対応
        imgs = it.get("mediumImageUrls") or []
        img = ""
        if imgs:
            img = imgs[0]["imageUrl"] if isinstance(imgs[0], dict) else imgs[0]
            img = re.sub(r"_ex=\d+x\d+", "_ex=300x300", img)
        return Product(
            name=clean_name(it.get("itemName", "")),
            price=int(it["itemPrice"]) if it.get("itemPrice") else None,
            url=it.get("affiliateUrl") or it.get("itemUrl", ""),
            image=img,
            review_average=float(it.get("reviewAverage") or 0),
            review_count=int(it.get("reviewCount") or 0),
            shop=it.get("shopName", ""),
            item_code=it.get("itemCode", ""),
            caption=re.sub(r"<[^>]+>", " ", it.get("itemCaption", ""))[:400],
        )

    def search(self, keyword: str) -> List[Product]:
        data = self._get({
            "keyword": keyword,
            "hits": int(self.cfg.get("search_hits", 30)),
            "sort": self.cfg.get("sort", "-reviewCount"),
            "availability": 1,
            "imageFlag": 1,
        })
        return [self._parse(x) for x in data.get("Items", [])]

    def lookup(self, item_code: str) -> Optional[Product]:
        data = self._get({"itemCode": item_code, "hits": 1})
        items = data.get("Items", [])
        return self._parse(items[0]) if items else None


def _similar(a: str, b: str) -> bool:
    """同一商品の色違い・別ショップ出品をざっくり判定。"""
    from difflib import SequenceMatcher
    na, nb = re.sub(r"\W", "", a)[:40], re.sub(r"\W", "", b)[:40]
    return bool(na and nb) and SequenceMatcher(None, na, nb).ratio() >= 0.85


def select_products(items: List[Product], n: int, min_reviews: int, min_avg: float) -> List[Product]:
    picked: List[Product] = []
    for p in items:
        if p.review_count < min_reviews or p.review_average < min_avg or not p.url:
            continue
        if any(_similar(p.name, q.name) for q in picked):
            continue
        picked.append(p)
        if len(picked) >= n:
            break
    return picked


def amazon_search_url(query: str, tag: Optional[str]) -> str:
    url = f"https://www.amazon.co.jp/s?k={quote_plus(query)}"
    return f"{url}&tag={tag}" if tag else ""


def sample_products(keyword: str, n: int) -> List[Product]:
    """デモ用のダミー商品（実在しない）。"""
    head = keyword.split()[0]
    out = []
    for i in range(n):
        out.append(Product(
            name=f"サンプル{head} モデル{chr(65 + i)}（デモ用ダミー）",
            price=4980 + i * 3200,
            url="#demo",
            image="",
            review_average=round(4.6 - i * 0.15, 2),
            review_count=1200 - i * 180,
            shop=f"デモショップ{i + 1}",
            source="demo",
            item_code=f"demo:{i}",
        ))
    return out


def fetch_products(settings: Any, query: str, n: int) -> List[Product]:
    """設定に応じて商品を取得する。楽天が未設定なら空リスト。"""
    tag = settings.env("AMAZON_ASSOCIATE_TAG") if settings.affiliates.get("amazon", {}).get("enabled") else None
    if settings.ws.demo:
        products = sample_products(query, n)
        tag = tag or "demo-22"
    else:
        rcfg = settings.affiliates.get("rakuten", {})
        app_id, key = settings.env("RAKUTEN_APPLICATION_ID"), settings.env("RAKUTEN_ACCESS_KEY")
        if not (rcfg.get("enabled") and app_id and key):
            return []
        client = RakutenClient(rcfg, app_id, key, settings.env("RAKUTEN_AFFILIATE_ID"), settings.base_url)
        items = client.search(query)
        products = select_products(items, n, int(rcfg.get("min_review_count", 10)),
                                   float(rcfg.get("min_review_average", 3.8)))
        if len(products) < min(3, n):   # 条件が厳しすぎる場合は緩めて再選定
            products = select_products(items, n, 1, 0.0)
    for p in products:
        p.amazon_url = amazon_search_url(p.name[:40], tag)
    return products


def refresh_article_products(settings: Any, products: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """公開済み記事の価格・リンクを最新化する。販売終了品は sold_out フラグを立てる。"""
    rcfg = settings.affiliates.get("rakuten", {})
    app_id, key = settings.env("RAKUTEN_APPLICATION_ID"), settings.env("RAKUTEN_ACCESS_KEY")
    if not (app_id and key):
        raise RuntimeError("楽天APIの認証情報が未設定です。")
    client = RakutenClient(rcfg, app_id, key, settings.env("RAKUTEN_AFFILIATE_ID"), settings.base_url)
    out = []
    for p in products:
        if p.get("source") != "rakuten" or not p.get("item_code"):
            out.append(p)
            continue
        fresh = client.lookup(p["item_code"])
        q = dict(p)
        if fresh is None:
            q["sold_out"] = True
        else:
            q.update(price=fresh.price, url=fresh.url, image=fresh.image or p.get("image", ""),
                     review_average=fresh.review_average, review_count=fresh.review_count,
                     fetched_at=fresh.fetched_at, sold_out=False)
        out.append(q)
    return out


def find_offers(settings: Any, text: str) -> List[Dict[str, Any]]:
    """A8.net 等で手動登録した案件のうち、記事に関連するものを返す。"""
    found = []
    for o in settings.affiliates.get("offers", []) or []:
        if not o.get("enabled"):
            continue
        if any(k and k in text for k in o.get("keywords", [])):
            found.append(o)
    return found[:2]
