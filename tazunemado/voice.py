"""VOICEVOX で答えを読み上げる。

VOICEVOX（アプリ）を起動していると、パソコンの中に音声を作るサーバー（ポート 50021）が動く。
そこに文章を送って音声を作り、PipeWire（pw-play）などで再生する。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

from PySide6.QtCore import QThread, Signal

ENGINE_URL = "http://127.0.0.1:50021"
DEFAULT_SPEAKER = "ずんだもん（ノーマル）"
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def list_speakers(timeout: float = 2.0) -> list[tuple[str, int]]:
    """[(「ずんだもん（ノーマル）」, 3), ...] を返す。VOICEVOXが起動していなければ例外。"""
    with _OPENER.open(ENGINE_URL + "/speakers", timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    out = []
    for sp in data:
        for st in sp.get("styles", []):
            out.append((f"{sp['name']}（{st['name']}）", int(st["id"])))
    return out


def character_name(label: str) -> str:
    """「ずんだもん（ノーマル）」→「ずんだもん」（クレジット表示用）"""
    return label.split("（", 1)[0]


def speech_text(markdown: str, limit: int = 600) -> str:
    """読み上げ用に、コマンドや記号を取り除く。"""
    t = re.sub(r"```.*?(```|\Z)", "（コマンドは画面を見てね）", markdown, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)        # リンク
    t = re.sub(r"^\s*#+\s*", "", t, flags=re.M)            # 見出し
    t = re.sub(r"^\s*([-*+]|\d+\.)\s+", "", t, flags=re.M)  # 箇条書き
    t = re.sub(r"[*_>|~]", "", t)
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"[\U0001F300-\U0001FAFF☀-➿]", "", t)  # 絵文字
    t = re.sub(r"\n{2,}", "\n", t).strip()
    if len(t) > limit:
        cut = t.rfind("。", 0, limit)
        t = t[: cut + 1 if cut > 0 else limit] + "\n続きは画面を見てね。"
    return t


def sentences(text: str) -> list[str]:
    """長い文章を一度に送ると待たされるので、文ごとに分けて順に読む。"""
    parts = re.split(r"(?<=[。！？!?\n])", text)
    out, buf = [], ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        buf += p
        if len(buf) >= 20:
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return out


def _player() -> list[str] | None:
    for prog in ("pw-play", "paplay", "aplay"):
        if shutil.which(prog):
            return [prog]
    return None


class SpeakWorker(QThread):
    failed = Signal(str)
    started_speaking = Signal()

    def __init__(self, text: str, speaker_id: int, parent=None):
        super().__init__(parent)
        self.text = text
        self.speaker_id = speaker_id
        self._stop = False
        self._proc: subprocess.Popen | None = None

    def stop(self):
        self._stop = True
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()

    def _synth(self, s: str) -> bytes:
        q = urllib.parse.urlencode({"text": s, "speaker": self.speaker_id})
        req = urllib.request.Request(f"{ENGINE_URL}/audio_query?{q}", method="POST")
        with _OPENER.open(req, timeout=30) as r:
            query = r.read()
        req = urllib.request.Request(
            f"{ENGINE_URL}/synthesis?speaker={self.speaker_id}", data=query,
            headers={"Content-Type": "application/json"}, method="POST")
        with _OPENER.open(req, timeout=60) as r:
            return r.read()

    def run(self):
        player = _player()
        if not player:
            self.failed.emit("音を鳴らすソフト（pw-play）が見つかりませんでした。")
            return
        tmpdir = Path(tempfile.mkdtemp(prefix="tazunemado-voice-"))
        try:
            parts = sentences(self.text)
            # 1つ先の文を作っておくと、文と文の間が空きにくい
            next_wav = None
            for i, s in enumerate(parts):
                if self._stop:
                    break
                wav = next_wav if next_wav is not None else self._synth(s)
                path = tmpdir / f"{i}.wav"
                path.write_bytes(wav)
                if i == 0:
                    self.started_speaking.emit()
                self._proc = subprocess.Popen(player + [str(path)],
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                next_wav = None
                if i + 1 < len(parts) and not self._stop:
                    try:
                        next_wav = self._synth(parts[i + 1])
                    except Exception:  # noqa: BLE001
                        next_wav = None
                self._proc.wait()
        except Exception as e:  # noqa: BLE001
            if "Connection refused" in str(e) or "Errno 111" in str(e):
                self.failed.emit("VOICEVOXが起動していません。VOICEVOXを開いてから、もう一度押してください。")
            else:
                self.failed.emit(f"読み上げでエラーが起きました：{e}")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
