"""X (旧Twitter) API v2 への投稿。OAuth 1.0a ユーザーコンテキスト。

注意: X API は従量課金です。投稿1件ごとに費用が発生し、URLを含む投稿は割高な場合があります。
"""

from __future__ import annotations

from . import PublisherError


class XClient:
    name = "x"
    max_chars = 140   # 日本語は1文字=2カウント（上限280）なので、実質140文字

    def __init__(self, api_key: str, api_secret: str, access_token: str, access_secret: str):
        try:
            from requests_oauthlib import OAuth1Session
        except ImportError as e:  # pragma: no cover
            raise PublisherError("requests-oauthlib が必要です: pip install requests-oauthlib") from e
        self.session = OAuth1Session(api_key, client_secret=api_secret,
                                     resource_owner_key=access_token, resource_owner_secret=access_secret)

    def post(self, text: str, link: str = "", title: str = "", description: str = "", image: str = "") -> str:
        r = self.session.post("https://api.x.com/2/tweets", json={"text": text}, timeout=20)
        if r.status_code not in (200, 201):
            raise PublisherError(f"X 投稿失敗 ({r.status_code}): {r.text[:300]}")
        return r.json().get("data", {}).get("id", "")
