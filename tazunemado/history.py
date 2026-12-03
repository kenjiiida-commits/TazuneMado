"""相談の履歴を保存する（~/.local/share/tazunemado/history/）。

画像は大きいので保存せず、「画像あり」の印だけ残す。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


def history_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    d = base / "tazunemado" / "history"
    d.mkdir(parents=True, exist_ok=True)
    return d


def new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def _title(messages: list[dict]) -> str:
    for m in messages:
        if m["role"] == "user" and not m["content"].startswith("【実行結果】"):
            t = m["content"].strip().splitlines()[0] if m["content"].strip() else "（画像で相談）"
            return t[:40]
    return "（無題）"


def save(session_id: str, messages: list[dict]):
    if not messages:
        return
    clean = []
    for m in messages:
        c = {"role": m["role"], "content": m["content"]}
        if m.get("image"):
            c["had_image"] = True
        clean.append(c)
    data = {"id": session_id, "title": _title(messages), "updated": time.time(), "messages": clean}
    path = history_dir() / f"{session_id}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def load(session_id: str) -> dict:
    return json.loads((history_dir() / f"{session_id}.json").read_text(encoding="utf-8"))


def delete(session_id: str):
    (history_dir() / f"{session_id}.json").unlink(missing_ok=True)


def list_all(query: str = "") -> list[dict]:
    """新しい順。query があれば、質問・答えの中身から探す。"""
    out = []
    for f in history_dir().glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if query:
            body = " ".join(m["content"] for m in d.get("messages", []))
            if query.lower() not in (d.get("title", "") + body).lower():
                continue
        n_cmd = sum(1 for m in d.get("messages", []) if m["content"].startswith("【実行結果】"))
        out.append({"id": d.get("id", f.stem), "title": d.get("title", ""),
                    "updated": d.get("updated", f.stat().st_mtime), "commands": n_cmd})
    out.sort(key=lambda x: x["updated"], reverse=True)
    return out
