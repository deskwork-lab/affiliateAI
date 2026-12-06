# affiliateAI — アフィリエイト自動化システム

キーワード調査 → 商品データ取得 → 記事執筆 → サイト公開 → SNS告知 → 価格の更新 までを **GitHub Actions 上で毎日自動実行** する仕組みです。
あなたの作業は「AIが書いた記事の PR を確認してマージする」だけ（スマホでも可）。

```mermaid
flowchart LR
  A[キーワード調査<br/>Claude] --> B[楽天APIで商品取得<br/>価格・レビュー・アフィリンク]
  B --> C[記事執筆<br/>Claude]
  C --> D[表現チェック<br/>景表法・薬機法・ステマ]
  D --> E{PR レビュー<br/>あなたがマージ}
  E --> F[静的サイト生成<br/>GitHub Pages]
  F --> G[SNS 告知<br/>Bluesky / Threads / X]
  F --> H[週1 価格・在庫の更新]
  G --> I[1日2回 過去記事の再紹介]
```

## 戦略（なぜこの方法か）

| 方針 | 理由 |
|---|---|
| **ブログ（SEO）を収益の中心**、SNS は集客の補助 | 検索流入は購買意欲が高く、記事が資産として積み上がる。SNS だけで物販アフィリエイトは成約しにくい |
| **楽天API の実データ**（価格・レビュー数・評価）をもとに比較記事を書く | AI記事の弱点＝「事実が薄い・捏造」を、実在の商品データで補う |
| **SNS にはアフィリエイトリンクを貼らず、記事へ誘導** | プラットフォーム規約・アカウント凍結リスクを避け、信頼性を保つ |
| **人のレビューを1クリック挟む**（PR をマージしたら公開） | 低品質な量産は Google の「大量生成コンテンツの不正使用」ポリシーで評価が下がる。法令違反の表現も公開前に止められる |
| 初期ジャンルは **在宅ワーク・デスク環境** | 物販向きで単価もほどほど、健康・金融のような規制リスク（薬機法・金商法）が低い。`config/site.yaml` で変更可 |

**期待値について（正直に）**: 新規サイトが検索で評価されるまで通常 3〜6 か月以上かかり、収益が出る保証はありません。目安として 50〜100 記事を積み上げ、Search Console で反応のあるキーワードを伸ばしていく運用になります。

## 自動実行スケジュール

| ワークフロー | タイミング | 内容 |
|---|---|---|
| `generate.yml` | 毎日 6:00 JST | キューが減ったらキーワード調査 → 記事を生成して PR にまとめる |
| `deploy.yml` | PR マージ時 | サイトを生成して GitHub Pages に公開 → 新着記事を SNS で告知 |
| `social.yml` | 毎日 12:15 / 20:30 JST | しばらく紹介していない過去記事を SNS で再紹介 |
| `maintenance.yml` | 毎週月曜 3:00 JST | 公開記事の価格・在庫・リンクを楽天APIで更新、Threads トークン延長 |

---

## セットアップ

### 0. まずデモで動きを見る（APIキー不要）

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
.venv/bin/python -m affiliate_ai demo
```

```bash
.venv/bin/python -m affiliate_ai --demo serve
```

ブラウザで http://localhost:8000 を開くとダミー記事のサイトが見られます（`_demo/` に出力。本番データには影響しません）。

> 実際の記事生成には **Python 3.10 以上** が必要です（GitHub Actions では 3.12 を使うので、ローカルに無くても運用できます）。

### 1. ASP（アフィリエイト）に登録

| サービス | 必須 | メモ |
|---|---|---|
| [楽天アフィリエイト](https://affiliate.rakuten.co.jp/) | ◎ | 審査なし。アフィリエイトIDを控える |
| [楽天ウェブサービス](https://webservice.rakuten.co.jp/) | ◎ | アプリを登録し **applicationId / accessKey** を取得。「許可するWebサイト」に公開URLのドメインを登録（2026年の新API仕様） |
| [Amazonアソシエイト](https://affiliate.amazon.co.jp/) | ○ | サイト公開後に申請。180日以内に3件の売上で本審査。トラッキングID（`xxx-22`）を控える |
| [A8.net](https://www.a8.net/) 等 | 任意 | サービス案件（サブスク等）。提携したら `config/affiliates.yaml` の `offers` に登録 |

### 2. Claude API キー

[Anthropic Console](https://console.anthropic.com/) で API キーを発行します。

### 3. GitHub リポジトリを作成して push

GitHub Pages を無料で使うにはリポジトリを **Public** にします（Private の場合は有料プランか Cloudflare Pages 等を利用）。APIキーは Secrets に入るので公開されません。

```bash
git init && git add . && git commit -m "init"
```

```bash
git remote add origin https://github.com/<ユーザー名>/affiliateAI.git && git push -u origin main
```

GitHub のリポジトリ画面で次を設定:

1. **Settings → Pages → Source** を「GitHub Actions」に
2. **Settings → Actions → General → Workflow permissions** で「Allow GitHub Actions to create and approve pull requests」にチェックして Save（既定の権限は「Read」のままでOK。各ワークフローが必要な書き込み権限を個別に宣言しています）
3. **Settings → Secrets and variables → Actions** に `.env.example` の項目を登録（最低限 `ANTHROPIC_API_KEY` と楽天の3つ）

### 4. 設定ファイルを編集

- `config/site.yaml` … `site.base_url`（例: `https://<ユーザー名>.github.io/affiliateAI`）、`author`、`contact` を自分用に
- `config/sns.yaml` … 使う SNS をオン/オフ

### 5. SNS の認証情報（任意）

| SNS | 取得方法 | 費用 |
|---|---|---|
| Bluesky | 設定 → プライバシーとセキュリティ → アプリパスワード | 無料 |
| Threads | [Meta for Developers](https://developers.facebook.com/) でアプリ作成（Threads API）→ `threads_basic` と `threads_content_publish` 権限 → 長期アクセストークン発行（60日。週1で自動延長） | 無料 |
| X | Developer Console で OAuth 1.0a のキーを発行 | **従量課金**（URL付き投稿は割高な場合あり）。初期値 OFF |

### 6. 初回実行

GitHub の **Actions → Generate articles → Run workflow** で手動実行 → 数分後に PR が作成されます。内容を確認してマージすると、サイト公開と SNS 告知まで自動で進みます。

---

## あなたの日々の作業

1. **毎朝届く PR を確認してマージ**（PR の本文に「要確認の表現」が一覧で出ます。気になる箇所は GitHub 上でそのまま編集可）
2. 週1回くらい、Search Console と各 ASP の管理画面で成果を確認
3. 反応が良いテーマは `add-keyword` で関連キーワードを優先投入

公開モードは `config/site.yaml` の `content.publish_mode` で変えられます：`pr`（推奨）/ `auto`（レビューなし即公開・非推奨）/ `manual`（下書き保存）。

## コマンド一覧

`python -m affiliate_ai <コマンド>`（ローカルでは `.venv/bin/python -m affiliate_ai ...`）

| コマンド | 内容 |
|---|---|
| `check` | 設定と APIキーの状態を確認 |
| `research [-n 20]` | AI でキーワード候補を生成してキューに追加 |
| `keywords [--all]` | キーワードキューを表示 |
| `add-keyword "昇降デスク 電動 安い"` | キーワードを手動追加（優先度5） |
| `write [-n 1] [--keyword "..."]` | 記事を生成 |
| `approve <slug> / --all` | 下書きを公開状態に（manual モード） |
| `build [--drafts]` | 静的サイトを `dist/` に生成 |
| `serve [--drafts]` | サイトを生成してローカル表示 |
| `social announce / promote` | SNS 投稿（`--dry-run` で投稿せず文面だけ表示） |
| `refresh-products` | 公開記事の価格・リンクを最新化 |
| `status` | 記事数・キュー・投稿数 |
| `demo` | APIキーなしで全工程をデモ実行 |

## ファイル構成

```
config/            設定（サイト・ジャンル / ASP / SNS）
content/articles/  記事（Markdown + frontmatter。商品データも含む）
data/              キーワードキュー・SNS投稿ログ
affiliate_ai/      本体（writer.py=記事生成, products.py=楽天API, social.py=SNS, site_builder.py=サイト生成）
.github/workflows/ 自動実行
tests/             テスト（python -m unittest discover tests）
```

## 法令・規約への配慮（組み込み済み）

- **ステマ規制（2023年10月〜）**: 全ページ冒頭に「本ページはプロモーション（広告）を含みます。」、SNS 投稿には必ず `#PR` を付与（文字数を削っても表記とURLは残る）
- **景品表示法・薬機法**: 記事生成時に「最安・No.1・絶対・〇〇が治る・使ってみた」等の表現を検出し PR に一覧表示。AI には実体験の捏造や根拠のない数値を書かないよう指示
- **Amazonアソシエイト**: タグ設定時はフッターとプライバシーポリシーに規定の文言を表示
- **リンク属性**: 広告リンクはすべて `rel="sponsored noopener"`
- **運営者情報・プライバシーポリシー**: 自動生成（ASP 審査で求められることが多い）

自動チェックは補助です。最終的な表現の責任は運営者にあるので、PR の確認は省略しないでください。

## コストの目安

| 項目 | 目安 |
|---|---|
| Claude API（Opus 5.5、1日1記事＋SNS文面） | 月 $10〜15 程度（記事の長さ・effort で変動）。`llm.model` を `claude-sonnet-5-5` にすると約半分 |
| GitHub Actions / Pages | 無料（Public リポジトリ） |
| 楽天API・Bluesky・Threads | 無料 |
| X API | 従量課金（使う場合のみ） |
| 独自ドメイン | 任意（年 1,000〜2,000円程度） |

## トラブルシューティング

- **楽天APIが 403**: 楽天ウェブサービスのアプリ設定で「許可するWebサイト」に `site.base_url` のドメインが入っているか確認（Referer で照合されます）
- **PR が作られない**: Settings → Actions → General の「Allow GitHub Actions to create and approve pull requests」を確認
- **Threads に投稿できなくなった**: 長期トークンの期限切れ。再発行して Secret を更新
- **記事が公開されない**: `status: published` になっているか、`deploy.yml` が成功しているか確認

## カスタマイズ

- **ジャンル変更**: `config/site.yaml` の `niche`（theme / audience / categories / seed_keywords）を書き換えるだけ
- **記事の書き方**: `affiliate_ai/writer.py` の `ARTICLE_SYSTEM` / `PLAN_SYSTEM`
- **デザイン**: `affiliate_ai/templates/` と `affiliate_ai/static/style.css`
