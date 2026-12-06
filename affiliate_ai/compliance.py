"""景品表示法・ステマ規制・薬機法などのリスク表現チェック。

完全な法的チェックではなく「人がレビューすべき箇所」を洗い出すための補助です。
"""

from __future__ import annotations

import re
from typing import Dict, List

RULES = [
    (r"(業界最安|最安値|日本一|世界一|No\.?\s?1|ナンバーワン|世界初|業界初)",
     "根拠のない最上級表現の可能性（景品表示法の優良誤認）。出典を示すか言い換えてください。"),
    (r"(絶対に?|必ず|100[%％]|確実に|間違いなく)",
     "断定的な表現。効果や結果を保証する言い回しになっていないか確認してください。"),
    (r"(腰痛|肩こり|頭痛|眼精疲労|視力|むくみ|不眠|姿勢).{0,12}(治る|治す|治り|改善|解消|予防|効く|効果)",
     "健康上の効能効果の表現（薬機法・景品表示法）。「〜と感じる人もいる」等、断定しない表現に。"),
    (r"(実際に(使|試|購入)|使ってみ|試してみ|愛用して|私も(使|買)|購入しました|検証した結果)",
     "実体験の記述。実際に試していない場合は体験の捏造になります。口コミ・スペックベースの表現に。"),
    (r"(今だけ|残りわずか|在庫限り|今すぐ買わないと)",
     "根拠のない煽り表現（有利誤認の恐れ）。"),
]


def check(text: str) -> List[Dict[str, str]]:
    findings: List[Dict[str, str]] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for pattern, message in RULES:
            for m in re.finditer(pattern, line):
                findings.append({"line": str(lineno), "match": m.group(0), "message": message})
    return findings


def format_findings(findings: List[Dict[str, str]]) -> str:
    if not findings:
        return "要確認の表現は見つかりませんでした。"
    return "\n".join(f"- L{f['line']} 「{f['match']}」: {f['message']}" for f in findings)
