"""AI の窓口（kconsensus_mcp.py）の検査。合成票は tests/ の中だけで使う（公開画面には出さない）。"""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _call(db, calls):
    msgs = [{"jsonrpc": "2.0", "id": i + 1, "method": "tools/call", "params": {"name": n, "arguments": a}} for i, (n, a) in enumerate(calls)]
    out = subprocess.run([sys.executable, str(ROOT / "kconsensus_mcp.py")], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                         capture_output=True, text=True, env={**os.environ, "KCONSENSUS_DB": str(db)}, timeout=60).stdout
    return [json.loads(l)["result"] for l in out.splitlines()]


def test_mcp_reads_without_voter_ids(tmp_path):
    db = tmp_path / "t.sqlite"
    _call(db, [("consensus_topics", {})])           # 表を作る
    c = sqlite3.connect(db)
    c.execute("INSERT INTO topic (id, slug, name, lead, updated_at) VALUES (1,'t','試し','',datetime('now'))")
    for i in range(1, 5):
        c.execute("INSERT INTO statement (id, topic_id, text, origin) VALUES (?,1,?, 'seed')", (i, f"設問{i}"))
    # 2陣営×6人。設問1は全員賛成、設問2は陣営で割れる
    for v in range(12):
        side = 1 if v < 6 else -1
        for s, val in ((1, 1), (2, side), (3, side), (4, -side)):
            c.execute("INSERT INTO vote (statement_id, voter, value, created_at) VALUES (?,?,?,datetime('now'))", (s, f"voter-secret-{v}", val))
    c.commit(); c.close()
    r = _call(db, [("consensus_topics", {}), ("consensus_result", {"slug": "t"}), ("consensus_result", {"slug": "nai"}), ("consensus_reading", {"slug": "t"}), ("consensus_result", {})])
    assert not r[0]["isError"] and json.loads(r[0]["content"][0]["text"])["topics"][0]["votes"] == 48
    d = json.loads(r[1]["content"][0]["text"])
    assert d["voters"] == 12 and d["groups"] == 2
    assert d["consensus_top"][0]["id"] == 1
    assert "voter-secret" not in r[1]["content"][0]["text"]
    assert r[2]["isError"] and r[4]["isError"]
    assert json.loads(r[3]["content"][0]["text"])["ready"] is False
