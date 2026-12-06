"""Threads API への投稿（コンテナ作成 → 公開 の2段階）。"""

from __future__ import annotations

import time
from typing import Any, Dict

import requests

from . import PublisherError

BASE = "https://graph.threads.net/v1.0"


class Threads:
    name = "threads"
    max_chars = 500

    def __init__(self, user_id: str, access_token: str):
        self.user_id = user_id
        self.token = access_token

    def _post(self, path: str, data: Dict[str, Any]) -> Dict[str, Any]:
        r = requests.post(f"{BASE}/{path}", data={**data, "access_token": self.token}, timeout=30)
        if r.status_code != 200:
            raise PublisherError(f"Threads API エラー ({r.status_code}): {r.text[:300]}")
        return r.json()

    def _wait_ready(self, container_id: str, timeout: int = 60) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = requests.get(f"{BASE}/{container_id}", timeout=20,
                             params={"fields": "status,error_message", "access_token": self.token})
            status = r.json().get("status") if r.status_code == 200 else None
            if status in (None, "FINISHED", "PUBLISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                raise PublisherError(f"Threads コンテナが {status}: {r.json().get('error_message')}")
            time.sleep(3)

    def post(self, text: str, link: str = "", title: str = "", description: str = "", image: str = "") -> str:
        container = self._post(f"{self.user_id}/threads", {"media_type": "TEXT", "text": text})
        cid = container["id"]
        self._wait_ready(cid)
        published = self._post(f"{self.user_id}/threads_publish", {"creation_id": cid})
        return published.get("id", "")

    def refresh_token(self) -> Dict[str, Any]:
        """長期トークン（60日）の有効期限を延長する。"""
        r = requests.get("https://graph.threads.net/refresh_access_token", timeout=20,
                         params={"grant_type": "th_refresh_token", "access_token": self.token})
        if r.status_code != 200:
            raise PublisherError(f"Threads トークン更新失敗 ({r.status_code}): {r.text[:200]}")
        return r.json()
