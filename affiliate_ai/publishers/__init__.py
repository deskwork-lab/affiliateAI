"""SNS 投稿クライアント。各クラスは post(text, link, title, description, image) -> 投稿ID を実装する。"""

from __future__ import annotations

from typing import Any, Dict


class PublisherError(RuntimeError):
    pass


def make_publishers(settings) -> Dict[str, Any]:
    """有効かつ認証情報が揃っているプラットフォームのクライアントを返す。"""
    from .bluesky import Bluesky
    from .threads import Threads
    from .x import XClient

    cfg = settings.sns.get("platforms", {})
    env = settings.env
    pubs: Dict[str, Any] = {}
    if cfg.get("bluesky", {}).get("enabled") and env("BLUESKY_HANDLE") and env("BLUESKY_APP_PASSWORD"):
        pubs["bluesky"] = Bluesky(env("BLUESKY_HANDLE"), env("BLUESKY_APP_PASSWORD"))
    if cfg.get("threads", {}).get("enabled") and env("THREADS_ACCESS_TOKEN"):
        pubs["threads"] = Threads(env("THREADS_USER_ID") or "me", env("THREADS_ACCESS_TOKEN"))
    if cfg.get("x", {}).get("enabled") and all(env(k) for k in
                                               ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET")):
        pubs["x"] = XClient(env("X_API_KEY"), env("X_API_SECRET"), env("X_ACCESS_TOKEN"), env("X_ACCESS_TOKEN_SECRET"))
    return pubs


def enabled_platforms(settings) -> list:
    return [k for k, v in settings.sns.get("platforms", {}).items() if v.get("enabled")]
