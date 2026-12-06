"""AIの答えに出てきた「設定」の画面を、ボタンで直接開く。

例：「設定」→「サウンド」と書いてあれば、サウンドの設定画面を開くボタンを出す。
"""
from __future__ import annotations

import re
import shutil

from PySide6.QtCore import QProcess

# 画面の名前 → gnome-control-center のパネル名
PANELS: dict[str, str] = {
    "サウンド": "sound", "音": "sound",
    "Wi-Fi": "wifi", "WiFi": "wifi", "ワイファイ": "wifi",
    "ネットワーク": "network",
    "Bluetooth": "bluetooth", "ブルートゥース": "bluetooth",
    "ディスプレイ": "display", "画面": "display",
    "キーボード": "keyboard",
    "マウスとタッチパッド": "mouse", "マウス": "mouse", "タッチパッド": "mouse",
    "電源": "power",
    "外観": "ubuntu", "デスクトップ": "ubuntu", "Ubuntuデスクトップ": "ubuntu",
    "背景": "background",
    "通知": "notifications",
    "検索": "search",
    "アプリ": "applications", "アプリケーション": "applications",
    "プライバシー": "privacy", "プライバシーとセキュリティ": "privacy",
    "共有": "sharing",
    "オンラインアカウント": "online-accounts",
    "地域と言語": "region", "言語": "region",
    "日付と時刻": "datetime",
    "ユーザー": "users",
    "アクセシビリティ": "universal-access",
    "プリンター": "printers",
    "カラー": "color", "色": "color",
    "マルチタスク": "multitasking",
    "システム": "system",
}

LABEL = {v: k for k, v in reversed(list(PANELS.items()))}  # パネル名 → いちばん代表的な日本語名


def panels_in(text: str) -> list[str]:
    """答えの中の「設定」の画面を探す（重なりなし、出てきた順）。"""
    if "設定" not in text:
        return []
    found: list[str] = []
    for m in re.finditer(r"[「『]([^」』\n]{1,20})[」』]", text):
        name = m.group(1).strip()
        panel = PANELS.get(name)
        if panel and panel not in found:
            found.append(panel)
    return found[:3]


def available() -> bool:
    return shutil.which("gnome-control-center") is not None


def open_panel(panel: str) -> bool:
    if not available():
        return False
    return QProcess.startDetached("gnome-control-center", [panel])[0]
