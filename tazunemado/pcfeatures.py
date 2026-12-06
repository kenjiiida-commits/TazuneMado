"""このパソコンの「ちょっと特別なところ」を起動時に調べる（調べるだけ）。

見つけた特徴は、画面に表示し、AIにも伝える。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QThread, Signal


@dataclass
class Feature:
    title: str   # 短い名前（画面に出す）
    detail: str  # どういうことか、何に気をつけるか


def _run(args: list[str], timeout: int = 8) -> str:
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           env=dict(os.environ, LANG="C", LC_ALL="C"))
        return r.stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _gpus() -> list[str]:
    out = _run(["lspci"]) if shutil.which("lspci") else ""
    gpus = []
    for line in out.splitlines():
        if re.search(r"VGA compatible|3D controller|Display controller", line):
            name = line.split(": ", 1)[-1]
            name = re.sub(r"\s*\(rev [0-9a-f]+\)", "", name)
            gpus.append(name)
    return gpus


def _short_gpu(name: str) -> str:
    m = re.search(r"\[([^\]]+)\]\s*$", name)  # 「… [GeForce GT 730]」の括弧の中
    vendor = "NVIDIA" if "NVIDIA" in name else "AMD" if ("AMD" in name or "ATI" in name) else \
        "Intel" if "Intel" in name else ""
    base = m.group(1) if m else name.rsplit("]", 1)[-1].strip() or name
    return f"{vendor} {base}".strip() if vendor and vendor not in base else base


def detect() -> list[Feature]:
    feats: list[Feature] = []

    gpus = _gpus()
    if len(gpus) >= 2:
        names = "、".join(_short_gpu(g) for g in gpus)
        feats.append(Feature(
            f"GPUが{len(gpus)}つあります",
            f"{names}。画面のケーブルがどちらにつながっているかで、表示や動画・ゲームの設定が変わることがあります。"))
    if any("NVIDIA" in g for g in gpus):
        mods = Path("/proc/modules").read_text() if Path("/proc/modules").exists() else ""
        if re.search(r"^nvidia\s", mods, flags=re.M):
            feats.append(Feature("NVIDIAの専用ドライバーで動いています",
                                 "NVIDIA社のドライバーです。Ubuntuの大きな更新のあとに画面が出なくなったら、ドライバーを疑います。"))
        elif re.search(r"^nouveau\s", mods, flags=re.M):
            feats.append(Feature("NVIDIAのGPUは標準の無料ドライバー（nouveau）で動いています",
                                 "ふだん使いは問題ありませんが、ゲームや動画編集では性能が出にくいです。古いGPUは専用ドライバーがないこともあります。"))

    session = os.environ.get("XDG_SESSION_TYPE", "")
    if session == "wayland":
        feats.append(Feature("画面の仕組みは Wayland です",
                             "いまのUbuntuの標準です。古いソフトや一部の画面録画・リモート操作ソフトでは、うまく動かないことがあります。"))
    elif session == "x11":
        feats.append(Feature("画面の仕組みは X11（Xorg）です",
                             "古くからの仕組みです。ログイン画面の歯車ボタンで Wayland に切り替えることもできます。"))

    virt = _run(["systemd-detect-virt"]).strip() if shutil.which("systemd-detect-virt") else ""
    if virt and virt != "none":
        feats.append(Feature(f"仮想マシンの中で動いています（{virt}）",
                             "Wi-Fi・音・GPUなどは、仮想マシンのソフト側の設定で決まることがあります。"))

    try:
        kb = int(Path("/proc/meminfo").read_text().split()[1])
        gb = kb / 1024 / 1024
        if gb < 6:
            feats.append(Feature(f"メモリが少なめです（約{gb:.0f}GB）",
                                 "ブラウザのタブをたくさん開くと重くなりやすいです。AIを動かすのも大変です。"))
    except (OSError, ValueError, IndexError):
        pass

    try:
        du = shutil.disk_usage("/")
        free_gb = du.free / 1024 ** 3
        if free_gb < 15:
            feats.append(Feature(f"ディスクの空きが少なめです（残り約{free_gb:.0f}GB）",
                                 "更新やソフトのインストールに失敗しやすくなります。"))
    except OSError:
        pass

    if list(Path("/sys/class/power_supply").glob("BAT*")):
        feats.append(Feature("ノートパソコン（バッテリーあり）です",
                             "電源やスリープ、画面の明るさの設定が関係する相談があります。"))

    return feats


def as_prompt(feats: list[Feature]) -> str:
    if not feats:
        return ""
    return "このPCの特徴（たずね窓が自動で調べたもの。答えるときに考えに入れる）：\n" + \
        "\n".join(f"- {f.title}：{f.detail}" for f in feats)


class FeatureWorker(QThread):
    done = Signal(list)

    def run(self):
        try:
            self.done.emit(detect())
        except Exception:  # noqa: BLE001
            self.done.emit([])
