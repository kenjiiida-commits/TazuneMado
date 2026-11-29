"""LM Studio（OpenAI互換サーバー）とのやり取り。外部ライブラリは使いません。"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from PySide6.QtCore import QThread, Signal

# localhost への接続にプロキシを使わない
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


VISION_ERROR = ("このAIモデルは画像を読めないようです。\n"
                "画像を読めるモデル（例：Gemma 4 E4B）に切り替えるか、画像を外して文章で相談してください。")


def http_body(err: urllib.error.HTTPError) -> str:
    """エラー本文は1回しか読めないので、読んだものを覚えておく。"""
    if not hasattr(err, "_tazune_body"):
        try:
            err._tazune_body = err.read().decode("utf-8", "replace")[:500]
        except Exception:  # noqa: BLE001
            err._tazune_body = ""
    return err._tazune_body


def is_vision_error(err: Exception) -> bool:
    if not isinstance(err, urllib.error.HTTPError):
        return False
    body = http_body(err).lower()
    return any(w in body for w in ("image", "vision", "multimodal", "mmproj", "画像"))


def friendly_error(err: Exception, base_url: str) -> str:
    text = str(err)
    if isinstance(err, urllib.error.HTTPError):
        body = http_body(err)
        if is_vision_error(err):
            return VISION_ERROR
        if err.code == 404:
            return ("LM Studioにつながりましたが、モデルが見つかりません。\n"
                    "LM Studioでモデルを読み込んで（Load）から、もう一度送ってください。")
        return f"LM Studioがエラーを返しました（{err.code}）。\n{body}"
    if ("Connection refused" in text or "Errno 111" in text) and ":1234" not in base_url:
        return ("AIにつながりません。パソコンを起動したばかりなら、少し待ってから「再読み込み」を押してください。"
                f"（接続先：{base_url}）")
    if "Connection refused" in text or "Errno 111" in text:
        return ("LM Studioにつながりません。\n"
                "LM Studioの「Developer（開発者）」画面で「Start Server」を押して、"
                f"サーバーを起動してください。（接続先：{base_url}）")
    if "timed out" in text:
        return "LM Studioからの返事が時間内に来ませんでした。モデルが大きすぎるかもしれません。"
    return f"LM Studioとの通信でエラーが起きました：{text}"


def list_models(base_url: str, timeout: float = 3.0) -> list[str]:
    req = urllib.request.Request(base_url.rstrip("/") + "/models",
                                 headers={"Authorization": "Bearer lm-studio"})
    with _OPENER.open(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    ids = [m.get("id", "") for m in data.get("data", [])]
    # 文字埋め込み用モデルは会話に使えないので外す
    return [i for i in ids if i and "embed" not in i.lower()]


_THINK_RE = re.compile(r"<think>.*?</think>", re.S)


def visible_text(full: str) -> tuple[str, bool]:
    """考え中の部分（<think>…</think>）を隠す。戻り値：(表示する文, 考え中かどうか)"""
    text = _THINK_RE.sub("", full)
    thinking = False
    if "<think>" in text:
        text = text.split("<think>", 1)[0]
        thinking = True
    return text.lstrip(), thinking


class ChatWorker(QThread):
    chunk = Signal(str)       # 新しく届いた文字
    thinking = Signal()       # 考え中（推論モデル）
    finished_ok = Signal(str)  # 全文
    failed = Signal(str)
    no_think_unsupported = Signal()  # このモデルは「考えない」指示を受け付けなかった

    def __init__(self, base_url: str, model: str, messages: list[dict],
                 no_think: bool = False, parent=None):
        super().__init__(parent)
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.messages = messages
        self.no_think = no_think
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        if self.no_think:
            try:
                self._run(no_think=True)
                return
            except urllib.error.HTTPError as e:
                # 「考えない」指示に対応していないモデルは 400 を返すので、指示なしでやり直す
                if e.code not in (400, 422) or is_vision_error(e):
                    self.failed.emit(friendly_error(e, self.base_url))
                    return
                self.no_think_unsupported.emit()
            except Exception as e:  # noqa: BLE001
                self.failed.emit(friendly_error(e, self.base_url))
                return
        try:
            self._run(no_think=False)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(friendly_error(e, self.base_url))

    def _run(self, no_think: bool):
        body = {
            "model": self.model or "local-model",
            "messages": self.messages,
            "temperature": 0.3,
            "stream": True,
        }
        if no_think:
            # LM Studio・llama.cpp系で使われる「考えない」の指示（効く書き方はモデルによって違う）
            body["reasoning"] = "off"
            body["reasoning_effort"] = "none"
            body["chat_template_kwargs"] = {"enable_thinking": False}
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer lm-studio"},
        )
        full = ""
        r = _OPENER.open(req, timeout=600)  # 接続エラーはここで上に投げる
        try:
            with r:
                for raw in r:
                    if self._stop:
                        break
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        obj = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    choices = obj.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    if delta.get("reasoning_content") or delta.get("reasoning"):
                        self.thinking.emit()
                    piece = delta.get("content") or ""
                    if piece:
                        full += piece
                        self.chunk.emit(piece)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(friendly_error(e, self.base_url))
