"""AIの接続先を見つける。

対応している接続先：
  - Ubuntu公式AI（gemma4 snap）… sudo snap install gemma4 で入る。ポート 8336
  - LM Studio                     … ポート 1234
  - 手入力のURL
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass

from . import llm

AUTO, SNAP, LMSTUDIO, CUSTOM = "auto", "snap", "lmstudio", "custom"
LMSTUDIO_URL = "http://localhost:1234/v1"
SNAP_NAME = "gemma4"

BACKEND_LABEL = {
    SNAP: "Ubuntu公式AI（gemma4）",
    LMSTUDIO: "LM Studio",
    CUSTOM: "手入力の接続先",
}


@dataclass
class Found:
    kind: str
    url: str
    models: list[str]

    @property
    def label(self) -> str:
        return BACKEND_LABEL.get(self.kind, self.kind)


def snap_command() -> str | None:
    return shutil.which(SNAP_NAME) or ("/snap/bin/gemma4" if os.path.exists("/snap/bin/gemma4") else None)


def snap_installed() -> bool:
    return snap_command() is not None


def snap_status_text() -> str:
    cmd = snap_command()
    if not cmd:
        return ""
    try:
        r = subprocess.run([cmd, "status"], capture_output=True, text=True, timeout=8)
        return r.stdout + r.stderr
    except (OSError, subprocess.SubprocessError):
        return ""


def snap_openai_urls() -> list[str]:
    """gemma4 status からOpenAI互換の接続先を取り出す。エンジンによって /v1 か /v3 になる。"""
    urls = []
    text = snap_status_text()
    m = re.search(r"openai:\s*(?:\n\s*url:\s*)?(https?://\S+)", text)
    if m:
        urls.append(m.group(1).rstrip("/"))
    for u in ("http://127.0.0.1:8336/v3", "http://127.0.0.1:8336/v1"):
        if u not in urls:
            urls.append(u)
    return urls


def _try(url: str, timeout: float = 1.5) -> list[str] | None:
    try:
        return llm.list_models(url, timeout=timeout)
    except Exception:  # noqa: BLE001
        return None


def find(mode: str, custom_url: str = "") -> Found | None:
    """設定に合わせて接続先を探す。見つからなければ None。"""
    order: list[tuple[str, str]] = []
    if mode == CUSTOM and custom_url:
        order.append((CUSTOM, custom_url.rstrip("/")))
    if mode in (AUTO, SNAP) and snap_installed():
        order += [(SNAP, u) for u in snap_openai_urls()]
    if mode in (AUTO, LMSTUDIO):
        order.append((LMSTUDIO, LMSTUDIO_URL))
    for kind, url in order:
        models = _try(url)
        if models is not None:
            return Found(kind, url, models)
    return None


def disk_free_gb() -> float:
    try:
        return shutil.disk_usage("/var/lib/snapd").free / 1024 ** 3
    except OSError:
        return shutil.disk_usage("/").free / 1024 ** 3


def snap_progress_line() -> str:
    """snap のインストールの、いまの作業内容を1行で返す（管理者権限は不要）。"""
    try:
        r = subprocess.run(["snap", "tasks", "--last=install"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    doing = [ln for ln in r.stdout.splitlines() if ln.startswith("Doing")]
    if not doing:
        return ""
    # 「Doing  2026-11-29T10:00:00  -  Download snap "gemma4" (12) from channel ...  (45.2%)」
    parts = re.split(r"\s{2,}", doing[-1].strip())
    return parts[-1] if parts else ""
