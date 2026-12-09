"""ほかの窓から相談を受け取る（例：くみ窓の「たずね窓に相談する」ボタン）。

    tazunemado --consult ファイルのパス

- たずね窓がまだ開いていなければ、起動してファイルの中身を相談として送る。
- もう開いていれば、開いているたずね窓に中身を渡して、新しく起動した方はすぐ終わる。
  受け渡しには、このユーザー専用の小さな通り道（UNIXソケット）を使う（外からはつながらない）。
"""
from __future__ import annotations

import json
import os
import socket
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal

MAX_CHARS = 20000


def socket_path() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/tazunemado-{os.getuid()}"
    Path(base).mkdir(parents=True, exist_ok=True, mode=0o700)
    return Path(base) / "tazunemado.sock"


def parse_args(argv: list[str]) -> tuple[str | None, list[str]]:
    """--consult のファイルを取り出す。戻り値：(ファイルのパス, 残りの引数)"""
    path, rest, i = None, [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--consult" and i + 1 < len(argv):
            path = argv[i + 1]
            i += 2
            continue
        if a.startswith("--consult="):
            path = a.split("=", 1)[1]
        else:
            rest.append(a)
        i += 1
    return path, rest


def read_file(path: str) -> str:
    try:
        text = Path(path).expanduser().read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    return text[:MAX_CHARS]


def send_to_running(text: str) -> bool:
    """開いているたずね窓に渡す。渡せたら True。"""
    sp = socket_path()
    if not sp.exists():
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(3)
            s.connect(str(sp))
            s.sendall(json.dumps({"consult": text}, ensure_ascii=False).encode("utf-8"))
            s.shutdown(socket.SHUT_WR)
            return s.recv(16) == b"ok"
    except OSError:
        return False


class Receiver(QObject):
    """開いているたずね窓の側で、相談を待ち受ける。"""
    received = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sock: socket.socket | None = None

    def start(self) -> bool:
        sp = socket_path()
        if sp.exists():
            try:  # ほかのたずね窓がもう待ち受けていたら、横取りしない
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as t:
                    t.settimeout(1)
                    t.connect(str(sp))
                return False
            except OSError:
                pass
        try:
            if sp.exists():
                sp.unlink()  # 前に落ちたときの残り
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.bind(str(sp))
            os.chmod(sp, 0o600)
            self.sock.listen(4)
        except OSError:
            self.sock = None
            return False
        threading.Thread(target=self._loop, daemon=True).start()
        return True

    def _loop(self):
        while self.sock:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                conn.settimeout(3)
                data = b""
                try:
                    while len(data) < MAX_CHARS * 4 + 1000:
                        chunk = conn.recv(65536)
                        if not chunk:
                            break
                        data += chunk
                    text = json.loads(data.decode("utf-8")).get("consult", "")
                    conn.sendall(b"ok")
                except (OSError, ValueError):
                    continue
            if isinstance(text, str) and text.strip():
                self.received.emit(text.strip()[:MAX_CHARS])

    def stop(self):
        s, self.sock = self.sock, None
        if s:
            try:
                s.close()
                socket_path().unlink(missing_ok=True)
            except OSError:
                pass
