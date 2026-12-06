"""Bluesky (AT Protocol) への投稿。アプリパスワードで認証する。"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import requests

from . import PublisherError

PDS = "https://bsky.social/xrpc"
URL_RE = re.compile(r"https?://[^\s　]+")
TAG_RE = re.compile(r"(?<![\w#])#([^\s#　、。!！?？]+)")


def _byte_span(text: str, start: int, end: int) -> Dict[str, int]:
    return {"byteStart": len(text[:start].encode("utf-8")), "byteEnd": len(text[:end].encode("utf-8"))}


def build_facets(text: str) -> List[Dict[str, Any]]:
    """URL とハッシュタグをリンク化するための facet（位置はUTF-8のバイト単位）。"""
    facets = []
    for m in URL_RE.finditer(text):
        facets.append({"index": _byte_span(text, m.start(), m.end()),
                       "features": [{"$type": "app.bsky.richtext.facet#link", "uri": m.group(0)}]})
    for m in TAG_RE.finditer(text):
        facets.append({"index": _byte_span(text, m.start(), m.end()),
                       "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": m.group(1)}]})
    return facets


class Bluesky:
    name = "bluesky"
    max_chars = 300

    def __init__(self, handle: str, app_password: str):
        self.handle = handle
        self.app_password = app_password
        self._session: Optional[Dict[str, Any]] = None

    def _login(self) -> Dict[str, Any]:
        if self._session is None:
            r = requests.post(f"{PDS}/com.atproto.server.createSession",
                              json={"identifier": self.handle, "password": self.app_password}, timeout=20)
            if r.status_code != 200:
                raise PublisherError(f"Bluesky ログイン失敗 ({r.status_code}): {r.text[:200]}")
            self._session = r.json()
        return self._session

    def _upload_thumb(self, image_url: str) -> Optional[Dict[str, Any]]:
        try:
            img = requests.get(image_url, timeout=15)
            if img.status_code != 200 or len(img.content) > 950_000:
                return None
            s = self._login()
            r = requests.post(f"{PDS}/com.atproto.repo.uploadBlob", data=img.content, timeout=30,
                              headers={"Authorization": f"Bearer {s['accessJwt']}",
                                       "Content-Type": img.headers.get("Content-Type", "image/jpeg")})
            return r.json().get("blob") if r.status_code == 200 else None
        except requests.RequestException:
            return None

    def post(self, text: str, link: str = "", title: str = "", description: str = "", image: str = "") -> str:
        s = self._login()
        record: Dict[str, Any] = {
            "$type": "app.bsky.feed.post",
            "text": text,
            "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "langs": ["ja"],
            "facets": build_facets(text),
        }
        if link:
            external: Dict[str, Any] = {"uri": link, "title": title[:300], "description": description[:300]}
            if image:
                blob = self._upload_thumb(image)
                if blob:
                    external["thumb"] = blob
            record["embed"] = {"$type": "app.bsky.embed.external", "external": external}
        r = requests.post(f"{PDS}/com.atproto.repo.createRecord", timeout=20,
                          headers={"Authorization": f"Bearer {s['accessJwt']}"},
                          json={"repo": s["did"], "collection": "app.bsky.feed.post", "record": record})
        if r.status_code != 200:
            raise PublisherError(f"Bluesky 投稿失敗 ({r.status_code}): {r.text[:200]}")
        return r.json().get("uri", "")
