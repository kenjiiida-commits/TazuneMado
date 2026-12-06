"""週に一度の「今週のLinuxニュース」。

ニュースは、週に一度の自動収集が GitHub の news/latest.json に書き込む。
たずね窓は起動時にそれを読み込み、最初の画面とAIへの説明に使う。
読み込めないときは、前回読み込んだもの（このPCに保存）を使う。
"""
from __future__ import annotations

import json
import urllib.request

from PySide6.QtCore import QThread, Signal

from .history import history_dir

NEWS_URL = "https://raw.githubusercontent.com/kenjiiida-commits/TazuneMado/main/news/latest.json"


def _cache():
    return history_dir().parent / "news.json"


def load_cache() -> dict | None:
    try:
        return json.loads(_cache().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def fetch(timeout: float = 8.0) -> dict | None:
    """ネットから読み込む。だめなら保存してあるものを返す。"""
    try:
        with urllib.request.urlopen(NEWS_URL, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            _cache().write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            return data
    except Exception:  # noqa: BLE001
        pass
    return load_cache()


def items(data: dict | None) -> list[dict]:
    if not data:
        return []
    return [i for i in data.get("items", []) if isinstance(i, dict) and i.get("title")]


def as_prompt(data: dict | None, limit: int = 1800) -> str:
    """AIに渡す「最近のニュース」。AIの知識が古いところを補う。"""
    its = items(data)
    if not its:
        return ""
    lines = [f"## 最近のLinuxの話題（{data.get('updated', '')}時点。たずね窓が週に一度集めたもの）",
             "あなたの知識より新しいことがある。相談に関係するときは、こちらを優先して考える。"]
    for i in its:
        line = f"- [{i.get('category', '')}] {i['title']}：{i.get('summary', '')}"
        if sum(len(x) for x in lines) + len(line) > limit:
            break
        lines.append(line)
    return "\n".join(lines)


class NewsWorker(QThread):
    done = Signal(object)

    def run(self):
        self.done.emit(fetch())
