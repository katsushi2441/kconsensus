#!/usr/bin/env python3
"""Kurage 合意形成AI（合意点マップ）（kconsensus）— AI の窓口（MCP サーバー・stdio・読むだけ・2026-12-05）。

Claude Code / Claude Desktop / Codex などの AI から、画面と同じ集計を読む。
  - consensus_topics  … 論点（テーマ）の一覧と、設問の数・票の数
  - consensus_result  … 人が押した票の集計：意見グループの数、合意点（どのグループからも賛成が高い設問）と対立点、設問ごとの賛成率
  - consensus_reading … 自由記述・ニュースへの反応から AI が**読み取った**賛否の集計（推定。人の票とは別。精度つき）
集計は app/main.py の api_topics / api_result / api_reading をそのまま呼ぶ（画面と同じ数字・2か所に書かない）。
票が足りないときは、画面と同じく数字を出さずに「足りない」と返す（3問以上押した人が8人未満ならグループを作らない・1設問5票未満ならスコアを出さない）。
**書き込まない。** 票を入れる口・論点を立てる口・取り込む口は無い。投票者の識別子（cookie の乱数）も、反応を書いた人の名前も返さない。

kconsensus を置いたサーバーで、FastAPI と numpy が入った python で動かす。登録（Claude Code）:
  claude mcp add kconsensus -- python3 /path/to/kconsensus/kconsensus_mcp.py
別のデータベースを読むとき: -e KCONSENSUS_DB=/path/to/kconsensus.sqlite
プロトコル: MCP stdio transport（JSON-RPC 2.0・1行1メッセージ）。
"""
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from fastapi import HTTPException  # noqa: E402
from app import main as M  # noqa: E402  画面と同じ集計

VERSION = "1.0.0"


def _slug(a):
    s = str(a.get("slug") or "").strip()
    if not s:
        raise ValueError("slug を渡してください（consensus_topics の slug）")
    return s


def _stmt(x, keep_basis=False):
    d = {"id": x["id"], "text": x["text"], "origin": x.get("origin"), "votes": x.get("votes", x.get("read")),
         "agree": x["agree"], "disagree": x["disagree"], "agree_rate": x["agree_rate"],
         "consensus": x["consensus"], "divisive": x["divisive"], "note": x.get("note") or None}
    if "by_group" in x:
        d["by_group"] = x["by_group"]
    if keep_basis:
        d["basis"] = x.get("basis")
    return d


def topics(a):
    return {**M.api_topics(), "note": "votes は人が画面で押した票の数。くわしくは consensus_result。"}


def result(a):
    r = M.api_result(_slug(a))
    limit = max(1, min(int(a.get("limit") or 50), 200))
    return {"topic": r["topic"], "voters": r["n_voters"], "votes": r["n_votes"], "groups": r["n_groups"], "note": r["note"] or None,
            "consensus_top": [_stmt(x, True) for x in r["consensus_top"]], "divisive_top": [_stmt(x, True) for x in r["divisive_top"]],
            "statements": [_stmt(x) for x in r["statements"][:limit]], "thresholds": r["thresholds"],
            "how": "consensus＝どの意見グループから見ても賛成が高いか（グループごとの賛成率の最小値）。divisive＝グループ間の賛成率の開き。"
                   "票が足りない設問は consensus が null で、note に理由が入る。人が押した票だけの集計（AI の読み取りは混ぜない）。"}


def reading(a):
    r = M.api_reading(_slug(a))
    if not r.get("ready"):
        return r
    def samp(x):
        return {k: [{"text": s["text"], "platform": s["platform"], "url": s["url"]} for s in v] for k, v in (x.get("samples") or {}).items()}
    return {"reactions": r["reactions"], "judged": r["judged"], "readers": r["n_readers"], "stances": r["n_stances"], "groups": r["n_groups"],
            "note": r["note"] or None, "accuracy": r["accuracy"],
            "consensus_top": [_stmt(x) | {"samples": samp(x)} for x in r["consensus_top"]],
            "divisive_top": [_stmt(x) | {"samples": samp(x)} for x in r["divisive_top"]],
            "warning": "これは自由記述から AI が読み取った推定で、投票ではない（15〜25%は読み違える）。人が押した票（consensus_result）とは別に扱い、"
                       "伝えるときは「読み取り」と明記し、もとの記述（samples）を添える。"}


TOOLS = [
    {"name": "consensus_topics", "description": "合意点マップの論点（テーマ）の一覧。slug・名前・説明・設問の数・人が押した票の数。",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "consensus_result", "description": "1つの論点について、人が押した賛否の集計。意見グループの数、合意点（どのグループからも賛成が高い設問）と対立点（グループで割れた設問）、設問ごとの賛成・反対・グループ別の賛成率。票が足りないときは数字を出さず理由を返す。",
     "inputSchema": {"type": "object", "properties": {"slug": {"type": "string", "description": "consensus_topics の slug"},
                                                     "limit": {"type": "integer", "description": "設問の件数（既定50）"}}, "required": ["slug"]}},
    {"name": "consensus_reading", "description": "1つの論点について、自由記述・ニュースへの反応から AI が読み取った賛否の集計（推定・人の票とは別）。合意点・対立点と、もとになった記述の例、読み取りの精度。",
     "inputSchema": {"type": "object", "properties": {"slug": {"type": "string", "description": "consensus_topics の slug"}}, "required": ["slug"]}},
]
FN = {"consensus_topics": topics, "consensus_result": result, "consensus_reading": reading}


def send(o):
    sys.stdout.write(json.dumps(o, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        mid, method, p = m.get("id"), m.get("method", ""), m.get("params") or {}
        if mid is None:
            continue
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": p.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                "serverInfo": {"name": "kconsensus", "version": VERSION},
                "instructions": "Kurage 合意形成AI（合意点マップ。賛否を集めて、意見がどう割れているかと、割れた人たちがそろって賛成した点を出す）の集計を読むだけの窓口です。"
                                "社内アンケートや住民の意見募集の結果から、合意できる点と割れている点をまとめる、会議の資料の下書きを作る、といった使い方をします。"
                                "数字は返ってきた値をそのまま使い、票が足りない設問を推測で埋めないでください。"
                                "consensus_reading は AI の読み取り（推定）なので、人が押した票（consensus_result）と混ぜず、読み取りであることと精度を添えてください。何も書き換えません。"}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            name, args = p.get("name", ""), p.get("arguments") or {}
            if name not in FN:
                send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": f"この道具は使えません: {name}"}], "isError": True}})
                continue
            try:
                text, err = json.dumps(FN[name](args), ensure_ascii=False, indent=1, default=str), False
            except HTTPException as e:
                text, err = str(e.detail), True
            except (ValueError, KeyError, TypeError, sqlite3.Error) as e:
                text, err = str(e), True
            send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": err}})
        else:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}})


if __name__ == "__main__":
    main()
