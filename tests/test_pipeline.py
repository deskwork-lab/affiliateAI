"""python -m unittest discover tests  で実行（APIキー不要）。"""

import tempfile
import unittest
from pathlib import Path

from affiliate_ai import compliance
from affiliate_ai.articles import load_all
from affiliate_ai.config import Settings, Workspace
from affiliate_ai.llm import MockLLM
from affiliate_ai.products import Product, RakutenClient, clean_name, select_products
from affiliate_ai.publishers.bluesky import build_facets
from affiliate_ai.research import research
from affiliate_ai.site_builder import build_site
from affiliate_ai.social import LIMITS, SocialManager, finalize, x_weight
from affiliate_ai.writer import _clean_body, write_next


class ProductTests(unittest.TestCase):
    def test_clean_name_removes_promo_but_keeps_name(self):
        self.assertEqual(clean_name("【楽天1位】送料無料 モニターアーム デュアル ガス圧式"), "モニターアーム デュアル ガス圧式")
        self.assertEqual(clean_name("ポイント10倍 昇降デスク 120cm"), "昇降デスク 120cm")

    def test_parse_format_v1_and_v2(self):
        v2 = {"itemName": "【SALE】テスト商品", "itemPrice": 1980, "affiliateUrl": "https://hb.afl.rakuten.co.jp/x",
              "itemUrl": "https://item.rakuten.co.jp/x", "mediumImageUrls": ["https://thumb/x.jpg?_ex=128x128"],
              "reviewAverage": "4.5", "reviewCount": 12, "shopName": "店", "itemCode": "shop:1"}
        p = RakutenClient._parse(v2)
        self.assertEqual((p.name, p.price, p.url), ("テスト商品", 1980, "https://hb.afl.rakuten.co.jp/x"))
        self.assertIn("_ex=300x300", p.image)
        v1 = {"Item": dict(v2, mediumImageUrls=[{"imageUrl": "https://thumb/y.jpg"}], affiliateUrl="")}
        p1 = RakutenClient._parse(v1)
        self.assertEqual(p1.url, "https://item.rakuten.co.jp/x")   # affiliateUrl が無ければ通常URL
        self.assertEqual(p1.image, "https://thumb/y.jpg")

    def test_select_filters_and_dedupes(self):
        mk = lambda name, avg, cnt: Product(name=name, price=1, url="u", review_average=avg, review_count=cnt)
        items = [mk("モニターアーム シングル 黒", 4.5, 100), mk("モニターアーム シングル 白", 4.4, 90),
                 mk("低評価アーム", 2.0, 500), mk("ガス圧アーム", 4.2, 50)]
        picked = select_products(items, 5, 10, 3.8)
        self.assertEqual([p.name for p in picked], ["モニターアーム シングル 黒", "ガス圧アーム"])


class ComplianceTests(unittest.TestCase):
    def test_flags_risky_phrases(self):
        text = "業界最安のチェアです。\n腰痛が改善すると話題。\n実際に使ってみた感想です。\n作業効率を改善する工夫"
        msgs = [f["match"] for f in compliance.check(text)]
        self.assertIn("業界最安", msgs)
        self.assertTrue(any("腰痛" in m for m in msgs))
        self.assertIn("実際に使", msgs)
        self.assertEqual(len([f for f in compliance.check("作業効率を改善する工夫")]), 0)


class SocialTests(unittest.TestCase):
    def test_bluesky_facets_use_utf8_byte_offsets(self):
        text = "新記事です #PR\nhttps://example.com/a"
        facets = build_facets(text)
        raw = text.encode("utf-8")
        spans = {raw[f["index"]["byteStart"]:f["index"]["byteEnd"]].decode() for f in facets}
        self.assertEqual(spans, {"#PR", "https://example.com/a"})

    def test_x_weight_and_truncation(self):
        self.assertEqual(x_weight("あいう abc"), 10)
        self.assertEqual(x_weight("https://example.com/" + "x" * 100), 23)
        out = finalize("x", "長い本文" * 100, "#PR\nhttps://example.com/a")
        self.assertLessEqual(x_weight(out), LIMITS["x"])
        self.assertTrue(out.endswith("#PR\nhttps://example.com/a"))   # 広告表記とURLは必ず残る


class WriterTests(unittest.TestCase):
    def test_clean_body_drops_invalid_markers_and_h1(self):
        body = "# タイトル\n本文\n[[product:1]]\n[[product:9]]\n[[offer:ok]]\n[[offer:ng]]"
        out = _clean_body(body, 2, ["ok"])
        self.assertNotIn("# タイトル", out)
        self.assertIn("[[product:1]]", out)
        self.assertNotIn("[[product:9]]", out)
        self.assertIn("[[offer:ok]]", out)
        self.assertNotIn("[[offer:ng]]", out)


class EndToEndTests(unittest.TestCase):
    def test_demo_pipeline_builds_compliant_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = Settings(Workspace(Path(tmp), demo=True))
            llm = MockLLM()
            self.assertGreater(len(research(s, llm, 4)), 0)
            results = write_next(s, llm, 2, "published")
            self.assertEqual(len(results), 2)
            # 下書きはビルドに含まれないこと
            draft = load_all(s.ws.articles_dir)[0]
            draft.meta["status"] = "draft"
            draft.save()
            built = build_site(s)
            self.assertEqual(len(built), 1)
            html = (s.ws.dist_dir / "articles" / built[0].slug / "index.html").read_text(encoding="utf-8")
            self.assertIn("本ページはプロモーション（広告）を含みます。", html)
            self.assertIn('rel="sponsored noopener"', html)
            self.assertIn('class="product-card', html)
            self.assertIn('class="compare"', html)
            self.assertNotIn("[[product:", html)
            self.assertNotIn(draft.slug, (s.ws.dist_dir / "sitemap.xml").read_text(encoding="utf-8"))
            for f in ("index.html", "robots.txt", "feed.xml", "about/index.html", "privacy/index.html", "404.html"):
                self.assertTrue((s.ws.dist_dir / f).exists(), f)
            # SNS dry-run は投稿ログに記録しない
            res = SocialManager(s, llm, dry_run=True).announce()
            self.assertTrue(res and all(r["status"] == "dry-run" for r in res))
            self.assertFalse((s.ws.data_dir / "sns_log.json").exists())


if __name__ == "__main__":
    unittest.main()
