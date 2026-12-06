"""コマンドライン: python -m affiliate_ai <command>"""

from __future__ import annotations

import argparse
import functools
import http.server
import socketserver
import sys
from datetime import date
from pathlib import Path
from typing import List, Optional

from . import compliance
from .articles import load_all
from .config import REPO_ROOT, Settings, Workspace


def _settings(args) -> Settings:
    root = Path(args.workspace) if args.workspace else (REPO_ROOT / "_demo" if args.demo else REPO_ROOT)
    return Settings(Workspace(root, demo=args.demo, dry_run=args.dry_run))


def _llm(s: Settings):
    from .llm import make_llm
    return make_llm(s)


# ---------------------------------------------------------------- commands

def cmd_check(args) -> int:
    s = _settings(args)
    env = s.env
    print(f"ワークスペース: {s.ws.root}")
    print(f"サイト: {s.site.get('name')}  ({s.base_url})")
    if "YOUR_GITHUB_NAME" in s.base_url:
        print("  ⚠️ config/site.yaml の site.base_url を自分の公開URLに書き換えてください")
    print(f"公開モード: {s.content.get('publish_mode')}\n")
    checks = [
        ("Claude (記事生成・必須)", ["ANTHROPIC_API_KEY"]),
        ("楽天 商品検索API", ["RAKUTEN_APPLICATION_ID", "RAKUTEN_ACCESS_KEY"]),
        ("楽天アフィリエイトID", ["RAKUTEN_AFFILIATE_ID"]),
        ("Amazonアソシエイト", ["AMAZON_ASSOCIATE_TAG"]),
        ("Bluesky", ["BLUESKY_HANDLE", "BLUESKY_APP_PASSWORD"]),
        ("Threads", ["THREADS_ACCESS_TOKEN"]),
        ("X (任意・有料)", ["X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"]),
    ]
    for label, keys in checks:
        ok = all(env(k) for k in keys)
        print(f"  {'✅' if ok else '⬜'} {label}{'' if ok else '  … 未設定: ' + ', '.join(k for k in keys if not env(k))}")
    pfs = [k for k, v in s.sns.get("platforms", {}).items() if v.get("enabled")]
    print(f"\nSNS（有効）: {', '.join(pfs) or 'なし'}")
    offers = [o for o in s.affiliates.get("offers", []) or [] if o.get("enabled")]
    print(f"手動登録の案件（有効）: {len(offers)} 件")
    if sys.version_info < (3, 10):
        print("\n⚠️ Python 3.10 以上が必要です（記事生成に使う anthropic SDK の要件）。"
              "デモ（--demo）は現在の Python でも動きます。")
    return 0


def cmd_research(args) -> int:
    from .research import research
    s = _settings(args)
    n = args.n or int(s.content.get("research_batch", 20))
    added = research(s, _llm(s), n)
    print(f"🔎 {len(added)} 件のキーワードをキューに追加しました")
    for k in added:
        print(f"   - {k}")
    return 0


def cmd_keywords(args) -> int:
    from .research import queue_for
    q = queue_for(_settings(args))
    rows = q.items if args.all else q.queued()
    print(f"キーワード {len(rows)} 件（{'全件' if args.all else '未執筆'}）")
    for x in rows:
        print(f"  [{x['status']:>8}] P{x['priority']} {x['keyword']}  {x.get('category') or ''}")
    return 0


def cmd_add_keyword(args) -> int:
    from .research import queue_for
    s = _settings(args)
    q = queue_for(s)
    for kw in args.keyword:
        print(("➕ 追加: " if q.add(kw, args.category or "", priority=args.priority, reason="manual") else "既に存在: ") + kw)
    q.save()
    return 0


def _status_for_mode(s: Settings) -> str:
    return "draft" if s.content.get("publish_mode") == "manual" else "published"


def cmd_write(args) -> int:
    from .writer import write_next
    s = _settings(args)
    llm = _llm(s)
    results = write_next(s, llm, args.n or 1, _status_for_mode(s), keyword=args.keyword)
    print(llm.usage_summary())
    return 0 if results else 1


def cmd_daily(args) -> int:
    """自動実行用: キューが少なければリサーチ → 記事執筆 → レポート出力。"""
    from .research import queue_for, research
    from .writer import write_next
    s = _settings(args)
    llm = _llm(s)
    q = queue_for(s)
    if len(q.queued()) < int(s.content.get("min_queue", 10)):
        added = research(s, llm, int(s.content.get("research_batch", 20)))
        print(f"🔎 キーワードを {len(added)} 件追加しました")
    count = args.count or int(s.content.get("articles_per_run", 1))
    results = write_next(s, llm, count, _status_for_mode(s))
    print(llm.usage_summary())
    if args.report:
        lines = [f"## 自動生成レポート（{date.today().isoformat()}）", ""]
        if not results:
            lines.append("記事は生成されませんでした。Actions のログを確認してください。")
        for art, findings in results:
            m = art.meta
            lines += [f"### {m['title']}", "",
                      f"- キーワード: `{m['keyword']}` / カテゴリ: {m['category']} / 商品: {len(m['products'])} 件",
                      f"- ファイル: `content/articles/{art.path.name}`", "",
                      "**要確認の表現（自動チェック）**", "", compliance.format_findings(findings), ""]
        lines += ["---", "マージすると公開され、SNS に自動で告知されます。修正が必要な場合はこの PR 上でファイルを編集してください。"]
        Path(args.report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if results else 1


def cmd_approve(args) -> int:
    s = _settings(args)
    n = 0
    for a in load_all(s.ws.articles_dir):
        if a.status == "draft" and (args.all or a.slug in args.slugs):
            a.meta["status"] = "published"
            a.meta["date"] = a.meta["updated"] = date.today().isoformat()
            a.save()
            print(f"📣 公開: {a.title}")
            n += 1
    print(f"{n} 件を公開状態にしました（`build` 後にデプロイされます）")
    return 0


def cmd_build(args) -> int:
    from .site_builder import build_site
    s = _settings(args)
    arts = build_site(s, include_drafts=args.drafts, base_url_override=args.base_url)
    print(f"🏗  {len(arts)} 記事でサイトを生成しました → {s.ws.dist_dir}")
    return 0


def cmd_serve(args) -> int:
    from .site_builder import build_site
    s = _settings(args)
    base = f"http://localhost:{args.port}"
    arts = build_site(s, include_drafts=args.drafts, base_url_override=base)
    print(f"🏗  {len(arts)} 記事でサイトを生成しました")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(s.ws.dist_dir))
    with socketserver.TCPServer(("127.0.0.1", args.port), handler) as httpd:
        print(f"🌐 {base}/ で表示中（Ctrl+C で終了）")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def cmd_social(args) -> int:
    from .social import SocialManager
    s = _settings(args)
    mgr = SocialManager(s, None, dry_run=args.dry_run)
    if not mgr.platforms:
        print("投稿可能な SNS がありません（config/sns.yaml と認証情報を確認してください）。")
        return 0
    mgr.llm = _llm(s)   # SNS が有効なときだけ Claude を初期化する
    results = mgr.announce() if args.action == "announce" else mgr.promote()
    errors = [r for r in results if r["status"].startswith("error")]
    return 1 if errors and len(errors) == len(results) else 0


def cmd_refresh(args) -> int:
    from .products import refresh_article_products
    s = _settings(args)
    changed = 0
    for a in load_all(s.ws.articles_dir):
        if not a.published or not a.meta.get("products"):
            continue
        before = a.meta["products"]
        try:
            after = refresh_article_products(s, before)
        except Exception as e:
            print(f"⚠️ {a.slug}: {e}")
            continue
        keys = ("price", "url", "sold_out", "review_count")
        if any(b.get(k) != c.get(k) for b, c in zip(before, after) for k in keys):
            a.meta["products"] = after
            a.meta["updated"] = date.today().isoformat()
            a.save()
            changed += 1
            print(f"🔄 更新: {a.title}")
    print(f"{changed} 記事の商品情報を更新しました")
    return 0


def cmd_threads_refresh(args) -> int:
    from .publishers.threads import Threads
    s = _settings(args)
    token = s.env("THREADS_ACCESS_TOKEN")
    if not token:
        print("THREADS_ACCESS_TOKEN が未設定です")
        return 0
    data = Threads(s.env("THREADS_USER_ID") or "me", token).refresh_token()
    days = int(data.get("expires_in", 0)) // 86400
    print(f"🔑 Threads トークンの有効期限を延長しました（残り約 {days} 日）")
    if data.get("access_token") and data["access_token"] != token:
        print("⚠️ 新しいトークンが発行されました。Secrets の THREADS_ACCESS_TOKEN を更新してください。")
    return 0


def cmd_status(args) -> int:
    from .research import queue_for
    from .social import SocialLog
    s = _settings(args)
    arts = load_all(s.ws.articles_dir)
    q = queue_for(s)
    log = SocialLog(s.ws.data_dir / "sns_log.json")
    pub = [a for a in arts if a.published]
    print(f"記事: 公開 {len(pub)} / 下書き {len(arts) - len(pub)}")
    print(f"キーワード: 未執筆 {len(q.queued())} / 全体 {len(q.items)}")
    print(f"SNS 投稿: {len(log.items)} 件")
    for a in arts[:10]:
        print(f"  {a.meta.get('date')} [{a.status}] {a.title}")
    return 0


def cmd_config_get(args) -> int:
    print(_settings(args).get(args.key, ""))
    return 0


def cmd_demo(args) -> int:
    """APIキーなしで全工程をデモ実行（_demo/ に出力）。"""
    import shutil
    from .research import research
    from .site_builder import build_site
    from .social import SocialManager
    from .writer import write_next
    root = REPO_ROOT / "_demo"
    if root.exists():
        shutil.rmtree(root)
    s = Settings(Workspace(root, demo=True))
    llm = _llm(s)
    print("① キーワード調査"); added = research(s, llm, 6); print(f"   {len(added)} 件追加\n")
    print("② 記事生成"); write_next(s, llm, 3, "published"); print()
    print("③ サイト生成"); build_site(s, base_url_override=f"http://localhost:{args.port}")
    print(f"   → {s.ws.dist_dir}\n")
    print("④ SNS 告知（dry-run: 実際には投稿しません）\n")
    SocialManager(s, llm, dry_run=True).announce()
    print(f"\nサイトを見るには:\n  python -m affiliate_ai --demo serve --port {args.port}")
    return 0


# ---------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="affiliate_ai", description="アフィリエイト自動化ツール")
    p.add_argument("--workspace", help="作業ディレクトリ（既定: リポジトリ直下）")
    p.add_argument("--demo", action="store_true", help="APIを使わないデモモード（_demo/ を使用）")
    p.add_argument("--dry-run", action="store_true", help="SNS に実際には投稿しない")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="設定とAPIキーの状態を確認").set_defaults(func=cmd_check)
    sp = sub.add_parser("research", help="AIでキーワード候補を生成しキューに追加")
    sp.add_argument("-n", type=int); sp.set_defaults(func=cmd_research)
    sp = sub.add_parser("keywords", help="キーワードキューを表示")
    sp.add_argument("--all", action="store_true"); sp.set_defaults(func=cmd_keywords)
    sp = sub.add_parser("add-keyword", help="キーワードを手動で追加")
    sp.add_argument("keyword", nargs="+"); sp.add_argument("--priority", type=int, default=5)
    sp.add_argument("--category"); sp.set_defaults(func=cmd_add_keyword)
    sp = sub.add_parser("write", help="キューから記事を生成")
    sp.add_argument("-n", type=int); sp.add_argument("--keyword"); sp.set_defaults(func=cmd_write)
    sp = sub.add_parser("daily", help="自動実行用（リサーチ+執筆+レポート）")
    sp.add_argument("--count", type=int, default=0); sp.add_argument("--report"); sp.set_defaults(func=cmd_daily)
    sp = sub.add_parser("approve", help="下書きを公開状態にする（manual モード用）")
    sp.add_argument("slugs", nargs="*"); sp.add_argument("--all", action="store_true"); sp.set_defaults(func=cmd_approve)
    sp = sub.add_parser("build", help="静的サイトを dist/ に生成")
    sp.add_argument("--drafts", action="store_true"); sp.add_argument("--base-url"); sp.set_defaults(func=cmd_build)
    sp = sub.add_parser("serve", help="サイトを生成してローカルで表示")
    sp.add_argument("--port", type=int, default=8000); sp.add_argument("--drafts", action="store_true")
    sp.set_defaults(func=cmd_serve)
    sp = sub.add_parser("social", help="SNS 投稿（announce: 新着告知 / promote: 過去記事の再紹介）")
    sp.add_argument("action", choices=["announce", "promote"]); sp.set_defaults(func=cmd_social)
    sub.add_parser("refresh-products", help="公開記事の価格・リンクを最新化").set_defaults(func=cmd_refresh)
    sub.add_parser("threads-refresh", help="Threads トークンの期限を延長").set_defaults(func=cmd_threads_refresh)
    sub.add_parser("status", help="記事・キュー・投稿の状況").set_defaults(func=cmd_status)
    sp = sub.add_parser("config-get", help="設定値を表示（例: content.publish_mode）")
    sp.add_argument("key"); sp.set_defaults(func=cmd_config_get)
    sp = sub.add_parser("demo", help="APIキーなしで全工程をデモ実行")
    sp.add_argument("--port", type=int, default=8000); sp.set_defaults(func=cmd_demo)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except Exception as e:  # 想定外のエラーも分かりやすく表示
        from .llm import LLMError
        if isinstance(e, (LLMError, FileNotFoundError, RuntimeError)):
            print(f"❌ {e}", file=sys.stderr)
            return 2
        raise
