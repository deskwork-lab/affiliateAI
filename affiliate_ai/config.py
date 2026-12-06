"""設定ファイル(.yaml)・環境変数(.env)・作業ディレクトリの読み込み。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent


def load_dotenv(path: Path) -> None:
    """.env を読み込む（既に設定済みの環境変数は上書きしない）。"""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


class Workspace:
    """記事・データ・ビルド成果物を置く場所。通常はリポジトリ直下、デモ時は _demo/。"""

    def __init__(self, root: Path, demo: bool = False, dry_run: bool = False):
        self.root = root.resolve()
        self.demo = demo
        self.dry_run = dry_run or demo
        self.root.mkdir(parents=True, exist_ok=True)

    @property
    def config_dir(self) -> Path:
        local = self.root / "config"
        return local if local.exists() else REPO_ROOT / "config"

    @property
    def articles_dir(self) -> Path:
        p = self.root / "content" / "articles"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def data_dir(self) -> Path:
        p = self.root / "data"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def dist_dir(self) -> Path:
        return self.root / "dist"


class Settings:
    def __init__(self, ws: Workspace):
        self.ws = ws
        load_dotenv(REPO_ROOT / ".env")
        load_dotenv(ws.root / ".env")
        self.site_cfg = self._load("site.yaml")
        self.affiliates = self._load("affiliates.yaml")
        self.sns = self._load("sns.yaml")

    def _load(self, name: str) -> Dict[str, Any]:
        path = self.ws.config_dir / name
        if not path.exists():
            raise FileNotFoundError(f"設定ファイルがありません: {path}")
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    # ---- よく使う値へのショートカット ----
    @property
    def site(self) -> Dict[str, Any]:
        return self.site_cfg.get("site", {})

    @property
    def niche(self) -> Dict[str, Any]:
        return self.site_cfg.get("niche", {})

    @property
    def content(self) -> Dict[str, Any]:
        return self.site_cfg.get("content", {})

    @property
    def llm(self) -> Dict[str, Any]:
        return self.site_cfg.get("llm", {})

    @property
    def base_url(self) -> str:
        return str(self.site.get("base_url", "")).rstrip("/")

    @property
    def categories(self) -> List[Dict[str, str]]:
        return list(self.niche.get("categories", []))

    def category_slug(self, name: str) -> str:
        for c in self.categories:
            if c.get("name") == name:
                return c.get("slug", "")
        return "other"

    def get(self, dotted: str, default: Any = None) -> Any:
        """'content.publish_mode' のようなドット区切りで site.yaml を参照する。"""
        cur: Any = self.site_cfg
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    @staticmethod
    def env(name: str) -> Optional[str]:
        v = os.environ.get(name, "").strip()
        return v or None


# ---- JSON ファイルの読み書き（キュー・投稿履歴など） ----

def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
