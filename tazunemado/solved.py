"""「👍 解決した」の記録（このPCの中だけ。~/.local/share/tazunemado/solved.json）。

似た相談が来たら、前に解決したときの手順を先に見せる。
"""
from __future__ import annotations

import json
import re
import time

from .history import history_dir


def _path():
    return history_dir().parent / "solved.json"


def load_all() -> list[dict]:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def add(question: str, answer: str):
    items = load_all()
    items = [i for i in items if not (i["question"] == question and i["answer"] == answer)]
    items.append({"question": question, "answer": answer, "time": time.time()})
    items = items[-200:]
    _path().write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


_STOP = {"出", "入", "見", "使", "開", "消", "変", "何", "方", "時", "今", "前", "後", "中", "上", "下", "的",
         "自分", "方法", "設定", "状態", "パソコン", "PC", "Ubuntu", "ubuntu", "エラー"}


def _tokens(s: str) -> set[str]:
    """漢字・カタカナ・英数字のかたまりを取り出す（ひらがなの「が」「ない」などは使わない）。"""
    toks = re.findall(r"[一-龥々ァ-ヴーA-Za-z0-9]+", s.replace("-", ""))
    return {t.lower() for t in toks if t not in _STOP}


def _score(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    hit = sum(1 for x in ta if any(x in y or y in x for y in tb))
    return hit / min(len(ta), len(tb))


def find_similar(question: str, threshold: float = 0.6) -> dict | None:
    from . import recipes
    topic = recipes.find(question)
    best, score = None, 0.0
    for item in load_all():
        sc = _score(question, item["question"])
        t2 = recipes.find(item["question"])
        if topic and t2 and topic.title == t2.title and sc > 0:
            sc = max(sc, 0.7)  # 同じ定番の話題（音・Wi-Fiなど）なら似ているとみなす
        if sc > score or (sc == score and best and item["time"] > best["time"]):
            best, score = item, sc
    return best if best and score >= threshold else None


def hint_text(item: dict) -> str:
    when = time.strftime("%m/%d", time.localtime(item["time"]))
    return (f"📌 **前に似た相談を解決したときの手順**（{when}「{item['question'][:40]}」）\n\n"
            f"{item['answer']}")
