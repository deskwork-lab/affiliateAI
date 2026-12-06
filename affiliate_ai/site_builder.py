"""Markdown記事から静的サイト（GitHub Pages 等でそのまま公開可能）を生成する。"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
from xml.sax.saxutils import escape as xml_escape

import markdown
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markdown.extensions.toc import slugify_unicode

from .articles import Article, load_all
from .config import PACKAGE_DIR

MARKER_P = r"(?:<p>\s*)?{}(?:\s*</p>)?"


def _yen(v: Optional[int]) -> str:
    return f"¥{v:,}" if isinstance(v, int) else "—"


class SiteBuilder:
    def __init__(self, settings, include_drafts: bool = False, base_url_override: Optional[str] = None):
        self.s = settings
        self.include_drafts = include_drafts
        self.base_url = (base_url_override or settings.base_url).rstrip("/")
        self.base_path = urlparse(self.base_url).path.rstrip("/")
        self.out = settings.ws.dist_dir
        self.env = Environment(loader=FileSystemLoader(str(PACKAGE_DIR / "templates")),
                               autoescape=select_autoescape(["html", "xml"]))
        self.env.filters["yen"] = _yen
        aff = settings.affiliates
        self.amazon_enabled = bool(aff.get("amazon", {}).get("enabled") and settings.env("AMAZON_ASSOCIATE_TAG"))
        self.env.globals.update(
            site=settings.site,
            categories=settings.categories,
            url=self.url,
            abs_url=self.abs_url,
            disclosure=aff.get("disclosure_text", "本ページはプロモーション（広告）を含みます。"),
            amazon_enabled=self.amazon_enabled or settings.ws.demo,
            analytics=settings.site.get("analytics", {}) or {},
            year=datetime.now().year,
            ai_disclosure=settings.content.get("ai_disclosure", True),
        )

    # ---- URL ヘルパー ----
    def url(self, path: str = "/") -> str:
        return f"{self.base_path}{path}"

    def abs_url(self, path: str = "/") -> str:
        return f"{self.base_url}{path}"

    # ---- 出力 ----
    def _write(self, rel: str, content: str) -> None:
        p = self.out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    def _render(self, template: str, rel: str, **ctx: Any) -> None:
        self._write(rel, self.env.get_template(template).render(**ctx))

    def _offers_by_id(self) -> Dict[str, Dict[str, Any]]:
        return {o["id"]: o for o in self.s.affiliates.get("offers", []) or [] if o.get("enabled") or self.s.ws.demo}

    def render_body(self, a: Article) -> Dict[str, Any]:
        md = markdown.Markdown(extensions=["tables", "toc", "sane_lists", "attr_list"],
                               extension_configs={"toc": {"toc_depth": "2-3", "slugify": slugify_unicode}})
        html = md.convert(a.body)
        products = a.meta.get("products", []) or []
        card = self.env.get_template("partials/product_card.html")
        offers = self._offers_by_id()

        def product_sub(m):
            i = int(m.group(1))
            return card.render(p=products[i - 1], n=i) if 1 <= i <= len(products) else ""

        def offer_sub(m):
            o = offers.get(m.group(1))
            return self.env.get_template("partials/offer.html").render(o=o) if o else ""

        html = re.sub(MARKER_P.format(r"\[\[product:(\d+)\]\]"), product_sub, html)
        html = re.sub(MARKER_P.format(r"\[\[offer:([\w-]+)\]\]"), offer_sub, html)
        compare = self.env.get_template("partials/compare.html").render(products=products) if products else ""
        html = re.sub(MARKER_P.format(r"\[\[compare\]\]"), lambda _: compare, html)
        return {"html": html, "toc": md.toc_tokens}

    def _jsonld(self, a: Article, url: str) -> str:
        data = [{
            "@context": "https://schema.org", "@type": "Article",
            "headline": a.title, "description": a.meta.get("description", ""),
            "datePublished": str(a.meta.get("date")), "dateModified": str(a.meta.get("updated") or a.meta.get("date")),
            "author": {"@type": "Organization", "name": self.s.site.get("author", "")},
            "publisher": {"@type": "Organization", "name": self.s.site.get("name", "")},
            "mainEntityOfPage": url,
        }, {
            "@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "ホーム", "item": self.abs_url("/")},
                {"@type": "ListItem", "position": 2, "name": a.meta.get("category", ""),
                 "item": self.abs_url(f"/category/{a.meta.get('category_slug', 'other')}/")},
                {"@type": "ListItem", "position": 3, "name": a.title, "item": url},
            ],
        }]
        return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")

    def _related(self, a: Article, pool: List[Article], k: int = 4) -> List[Article]:
        tags = set(a.meta.get("tags", []))

        def score(b: Article) -> int:
            return (3 if b.meta.get("category") == a.meta.get("category") else 0) + len(tags & set(b.meta.get("tags", [])))
        cands = [b for b in pool if b.slug != a.slug]
        return sorted(cands, key=score, reverse=True)[:k]

    def build(self) -> List[Article]:
        if self.out.exists():
            shutil.rmtree(self.out)
        self.out.mkdir(parents=True)
        shutil.copytree(PACKAGE_DIR / "static", self.out / "static")
        (self.out / ".nojekyll").write_text("")

        all_articles = load_all(self.s.ws.articles_dir)
        arts = [a for a in all_articles if a.published or self.include_drafts]

        for a in arts:
            url = self.abs_url(f"/articles/{a.slug}/")
            body = self.render_body(a)
            products = a.meta.get("products") or []
            og_image = next((p.get("image") for p in products if p.get("image")), "")
            self._render("article.html", f"articles/{a.slug}/index.html", a=a, m=a.meta, body=body,
                         canonical=url, jsonld=self._jsonld(a, url), og_image=og_image,
                         related=self._related(a, arts), draft=not a.published,
                         offer_pixels=[o.get("impression_pixel") for oid, o in self._offers_by_id().items()
                                       if oid in (a.meta.get("offers") or []) and o.get("impression_pixel")])

        self._render("index.html", "index.html", articles=arts, canonical=self.abs_url("/"))
        for c in self.s.categories:
            items = [a for a in arts if a.meta.get("category_slug") == c["slug"]]
            self._render("list.html", f"category/{c['slug']}/index.html", title=c["name"], articles=items,
                         canonical=self.abs_url(f"/category/{c['slug']}/"))
        self._render("about.html", "about/index.html", canonical=self.abs_url("/about/"))
        self._render("privacy.html", "privacy/index.html", canonical=self.abs_url("/privacy/"))
        self._render("404.html", "404.html", canonical=self.abs_url("/404.html"))
        self._write_sitemap(arts)
        self._write_feed(arts)
        self._write("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {self.abs_url('/sitemap.xml')}\n")
        return arts

    def _write_sitemap(self, arts: List[Article]) -> None:
        urls = [(self.abs_url("/"), datetime.now().date().isoformat())]
        urls += [(self.abs_url(f"/articles/{a.slug}/"), str(a.meta.get("updated") or a.meta.get("date")))
                 for a in arts if a.published]
        urls += [(self.abs_url(f"/category/{c['slug']}/"), None) for c in self.s.categories]
        body = "".join(f"<url><loc>{xml_escape(u)}</loc>{f'<lastmod>{d}</lastmod>' if d else ''}</url>" for u, d in urls)
        self._write("sitemap.xml", f'<?xml version="1.0" encoding="UTF-8"?>\n'
                                   f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>\n')

    def _write_feed(self, arts: List[Article]) -> None:
        items = []
        for a in [x for x in arts if x.published][:20]:
            d = datetime.fromisoformat(str(a.meta.get("date"))).replace(tzinfo=timezone.utc)
            link = self.abs_url(f"/articles/{a.slug}/")
            items.append(f"<item><title>{xml_escape(a.title)}</title><link>{link}</link><guid>{link}</guid>"
                         f"<pubDate>{format_datetime(d)}</pubDate>"
                         f"<description>{xml_escape(a.meta.get('description', ''))}</description></item>")
        self._write("feed.xml", f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
                                f"<title>{xml_escape(self.s.site.get('name', ''))}</title><link>{self.abs_url('/')}</link>"
                                f"<description>{xml_escape(self.s.site.get('tagline', ''))}</description>"
                                f"<language>ja</language>{''.join(items)}</channel></rss>\n")


def build_site(settings, include_drafts: bool = False, base_url_override: Optional[str] = None) -> List[Article]:
    return SiteBuilder(settings, include_drafts, base_url_override).build()
