"""文章生成AI(Claude)の呼び出し。デモ用のモック実装も含む。"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List, Optional


class LLMError(RuntimeError):
    pass


class ClaudeLLM:
    """Anthropic SDK 経由で Claude を呼ぶ。全リクエストをストリーミングで受ける（長文でのタイムアウト回避）。"""

    def __init__(self, cfg: Dict[str, Any]):
        try:
            import anthropic  # noqa: WPS433 (遅延 import: デモモードでは不要)
        except ImportError as e:  # pragma: no cover
            raise LLMError(
                "anthropic SDK が見つかりません。Python 3.10 以上で `pip install -r requirements.txt` を実行してください。"
            ) from e
        self.anthropic = anthropic
        self.client = anthropic.Anthropic(max_retries=4)
        self.model = cfg.get("model", "claude-opus-5-5")
        self.fallbacks = cfg.get("fallbacks", "default")
        self.usage: List[Dict[str, Any]] = []

    def _call(self, task: str, system: str, user: str, effort: str, max_tokens: int,
              schema: Optional[Dict[str, Any]] = None) -> str:
        output_config: Dict[str, Any] = {"effort": effort}
        if schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        kwargs: Dict[str, Any] = dict(
            model=self.model,
            max_tokens=max_tokens,
            # system はタスクごとに固定文なのでキャッシュ対象にする（可変情報は user 側に置く）
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_config=output_config,
        )
        if self.fallbacks:
            kwargs["betas"] = ["server-side-fallback-2026-07-01"]
            kwargs["fallbacks"] = self.fallbacks

        a = self.anthropic
        try:
            with self.client.beta.messages.stream(**kwargs) as stream:
                msg = stream.get_final_message()
        except a.AuthenticationError as e:
            raise LLMError("ANTHROPIC_API_KEY が無効です。") from e
        except a.BadRequestError as e:
            raise LLMError(f"リクエストが不正です: {e.message}") from e
        except a.RateLimitError as e:
            raise LLMError("レート制限に達しました。時間をおいて再実行してください。") from e
        except a.APIStatusError as e:
            raise LLMError(f"Claude API エラー ({e.status_code}): {e.message}") from e
        except a.APIConnectionError as e:
            raise LLMError("Claude API に接続できません。ネットワークを確認してください。") from e

        if msg.stop_reason == "refusal":
            raise LLMError(f"[{task}] 生成が安全上の理由で停止しました。キーワードを見直してください。")
        if msg.stop_reason == "max_tokens":
            raise LLMError(f"[{task}] 出力が max_tokens に達し途中で切れました。")

        u = msg.usage
        self.usage.append({
            "task": task,
            "input": getattr(u, "input_tokens", 0),
            "output": getattr(u, "output_tokens", 0),
            "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
        })
        return "".join(b.text for b in msg.content if b.type == "text").strip()

    def json(self, task: str, system: str, user: str, schema: Dict[str, Any],
             effort: str = "low", max_tokens: int = 16000, **_ctx: Any) -> Dict[str, Any]:
        text = self._call(task, system, user, effort, max_tokens, schema)
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError(f"[{task}] JSON の解析に失敗しました: {text[:200]}") from e

    def text(self, task: str, system: str, user: str, effort: str = "high",
             max_tokens: int = 64000, **_ctx: Any) -> str:
        return self._call(task, system, user, effort, max_tokens)

    def usage_summary(self) -> str:
        if not self.usage:
            return ""
        i = sum(x["input"] for x in self.usage)
        o = sum(x["output"] for x in self.usage)
        c = sum(x["cache_read"] for x in self.usage)
        return f"Claude 使用量: 入力 {i:,} / 出力 {o:,} / キャッシュ読込 {c:,} トークン（{len(self.usage)} リクエスト）"


class MockLLM:
    """API キーなしで全工程を試すためのモック。出力はダミー文章。"""

    usage: List[Dict[str, Any]] = []

    def json(self, task: str, system: str, user: str, schema: Dict[str, Any], **ctx: Any) -> Dict[str, Any]:
        if task == "research":
            base = ctx.get("seeds") or ["モニターアーム おすすめ"]
            cats = ctx.get("categories") or ["ガジェット"]
            suffixes = ["比較", "選び方", "おすすめ 安い", "失敗しない 選び方", "口コミ 評判"]
            out = []
            for i in range(int(ctx.get("n", 5))):
                kw = f"{base[i % len(base)].split()[0]} {suffixes[i % len(suffixes)]}"
                out.append({"keyword": kw, "intent": "comparison", "category": cats[i % len(cats)],
                            "priority": 5 - (i % 3), "reason": "デモ用の候補です"})
            return {"keywords": out}
        if task == "plan":
            kw = ctx["keyword"]
            head = kw.split()[0]
            return {
                "title": f"【2026年版】{head}のおすすめ5選｜失敗しない選び方と比較",
                "slug": ctx.get("slug_hint") or "demo-article",
                "description": f"{head}を選ぶときのポイントと、レビュー評価の高い製品を比較して紹介します。",
                "category": (ctx.get("categories") or ["ガジェット"])[0],
                "tags": [head, "比較", "在宅ワーク"],
                "product_query": head,
                "search_intent": f"{head}を買いたいが、どれを選べばよいか分からない",
                "outline": [
                    {"heading": "結論：迷ったらこの3つから選べばOK", "points": ["要点"]},
                    {"heading": f"{head}の選び方", "points": ["サイズ", "価格帯", "対応規格"]},
                    {"heading": f"{head}のおすすめ製品", "points": ["製品紹介"]},
                    {"heading": "比較表", "points": ["一覧"]},
                    {"heading": "よくある質問", "points": ["FAQ"]},
                    {"heading": "まとめ", "points": ["まとめ"]},
                ],
            }
        if task == "social":
            t = ctx.get("title", "記事")
            return {
                "bluesky": f"「{t}」を公開しました。選び方のポイントとレビュー評価の高い製品を比較しています。",
                "threads": f"在宅ワークの環境づくりで迷っている人へ。「{t}」をまとめました。選ぶときに見るべきポイントを先に整理しています。",
                "x": f"「{t}」を公開。選び方のポイントを先にまとめました。",
            }
        raise LLMError(f"MockLLM: 未対応のタスク {task}")

    def text(self, task: str, system: str, user: str, **ctx: Any) -> str:
        if task != "article":
            raise LLMError(f"MockLLM: 未対応のタスク {task}")
        plan = ctx["plan"]
        n = int(ctx.get("n_products", 0))
        offers = ctx.get("offer_ids") or []
        head = plan["tags"][0] if plan.get("tags") else "商品"
        parts = [
            f"{head}を探していると、種類が多くてどれを選べばよいか迷いますよね。"
            "この記事では、楽天市場でレビュー評価の高い製品をもとに、選び方のポイントと比較をまとめました。",
            "",
            "> **この記事はデモモードで生成されたサンプルです。** 実際の運用では Claude が商品データをもとに本文を書きます。",
            "",
            "## 結論：迷ったらこの3つから選べばOK",
            "",
            "- **総合力で選ぶなら**：1つ目に紹介する製品",
            "- **価格を抑えたいなら**：2つ目に紹介する製品",
            "- **機能を重視するなら**：3つ目に紹介する製品",
            "",
            f"## {head}の選び方",
            "",
            "### 1. 設置スペースとサイズを確認する",
            "",
            "購入前にデスクの奥行きと幅を測っておきましょう。サイズが合わないと返品の手間が発生します。",
            "",
            "### 2. 予算と必要な機能のバランスを見る",
            "",
            "高価格帯ほど機能は増えますが、使わない機能にお金を払う必要はありません。",
            "",
            f"## {head}のおすすめ製品",
            "",
        ]
        for i in range(1, n + 1):
            parts += [f"### {i}. 製品{i}", "", f"[[product:{i}]]", "",
                      "スペック表と口コミを見ると、使い勝手のよさを評価する声が多い製品です。", "",
                      "- **良い点**：レビュー件数が多く評価も安定している", "- **気になる点**：サイズはよく確認が必要", ""]
        for oid in offers:
            parts += [f"[[offer:{oid}]]", ""]
        parts += [
            "## 比較表", "", "[[compare]]", "",
            "## よくある質問", "", "### Q. 安いモデルでも大丈夫？", "",
            "A. 用途が限られているなら十分です。ただしレビューで耐久性を確認しておくと安心です。", "",
            "## まとめ", "", "まずは設置スペースと予算を決め、上の比較表から候補を絞り込むのがおすすめです。",
        ]
        return "\n".join(parts)

    def usage_summary(self) -> str:
        return "（デモモード: Claude API は呼び出していません）"


def make_llm(settings: Any) -> Any:
    if settings.ws.demo:
        return MockLLM()
    if not settings.env("ANTHROPIC_API_KEY") and not settings.env("ANTHROPIC_AUTH_TOKEN"):
        print("警告: ANTHROPIC_API_KEY が未設定です（`ant auth login` 済みならそのまま続行します）。", file=sys.stderr)
    return ClaudeLLM(settings.llm)
