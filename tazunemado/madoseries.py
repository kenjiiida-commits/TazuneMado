"""「〜窓」シリーズとの連携。

AIの答えに窓シリーズの名前が出てきたら、そのソフトを開くボタンを出す。
入っていなければ、GitHubのページ（ダウンロード先）を案内する。
"""
from __future__ import annotations

import configparser
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QProcess

GITHUB_USER = "kenjiiida-commits"


@dataclass
class Mado:
    name: str        # 日本語の名前
    repo: str        # GitHubのリポジトリ名
    purpose: str     # 何をするソフトか（AIへの説明にも使う）
    published: bool = True  # GitHubで公開済みか（未公開なら、このPCに入っているときだけ案内する）

    @property
    def url(self) -> str:
        return f"https://github.com/{GITHUB_USER}/{self.repo}/releases"


SERIES: list[Mado] = [
    Mado("みつけ窓", "MitsukeMado", "やりたいことからソフトを探して、ボタン1つで入れる・開く・消す"),
    Mado("いれ窓", "IreMado", "ダウンロードしたDEBファイルを、ダブルクリックでかんたんに入れる"),
    Mado("つなぎ窓", "TsunagiMado", "Wi-Fiのチップを調べて、合うドライバーを案内・インストールする"),
    Mado("うつし窓", "UtsushiMado", "Windowsからファイル・ブックマーク・壁紙を移し、代わりのソフトを案内する"),
    Mado("よみがえり窓", "YomigaeriMado", "Ubuntuを入れ直したあと、前に使っていたアプリをまとめて入れ直す"),
    Mado("くみ窓", "KumiMado", "CPU・メモリ・GPU・温度などパソコンの部品の情報を表示する"),
    Mado("極み窓", "Kiwami", "ファイルの種類の判別・名前の一括変更・圧縮と解凍をする"),
    Mado("きりはり窓", "KirihariMado", "YouTube向けにかんたんに動画を編集する（カット・字幕・VOICEVOXの声）"),
    Mado("もじ窓", "MojiMado", "日本語入力（Mozc・半角/全角キー）の設定を案内する", published=False),
    Mado("かざり窓", "KazariMado", "YouTubeのサムネイル画像を作る（縁取り文字・キャラ画像）"),
    Mado("えがき窓", "EgakiMado", "日本語で頼むと、パソコンの中のAIで絵（画像）を描く"),
    Mado("つむぎ窓", "TsumugiMado", "写真やイラストからスライドショー動画を作る"),
    Mado("ながめ窓", "Nagamemado", "写真をサムネ一覧で見て、大きく表示する（撮った場所を地図で見る）"),
    Mado("よみとり窓", "YomitoriMado", "紙の書類や画像の文字を読み取ってテキストにする（OCR）", published=False),
    Mado("とどけ窓", "TodokeMado", "宛先ごとに内容を変えたメールをまとめて送る", published=False),
]


def available() -> list[Mado]:
    """案内してよい窓：公開済みのもの＋このPCに入っているもの。"""
    return [m for m in SERIES if m.published or find_desktop(m)]


def prompt_section() -> str:
    lines = ["## 「〜窓」シリーズ（同じ作者のUbuntu用ソフト）",
             "相談の内容に合うものがあれば、名前をそのまま書いて紹介する（画面にそのソフトを開くボタンが出る）。"
             "合わないときは紹介しない。"]
    lines += [f"- {m.name}：{m.purpose}" for m in available()]
    return "\n".join(lines)


def mentioned(text: str) -> list[Mado]:
    """答えの中に出てきた窓シリーズ（出てきた順）。"""
    found = [(text.find(m.name), m) for m in available() if m.name in text]
    # 「みつけ窓」の中の「け窓」などの誤検出はないが、念のため長い名前を優先
    return [m for _, m in sorted(found, key=lambda x: x[0])]


def _desktop_dirs() -> list[Path]:
    dirs = [Path.home() / ".local/share/applications"]
    data = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share")
    dirs += [Path(d) / "applications" for d in data.split(":") if d]
    dirs.append(Path("/var/lib/snapd/desktop/applications"))
    return dirs


def find_desktop(mado: Mado) -> Path | None:
    """インストール済みなら、その .desktop ファイルを返す。"""
    for d in _desktop_dirs():
        if not d.is_dir():
            continue
        for f in d.glob("*.desktop"):
            try:
                cp = configparser.ConfigParser(interpolation=None, strict=False)
                cp.optionxform = str
                cp.read(f, encoding="utf-8")
                sec = cp["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError, OSError):
                continue
            names = [v for k, v in sec.items() if k == "Name" or k.startswith("Name[")]
            if any(mado.name in n or mado.repo.lower() == n.lower() for n in names) \
                    or f.stem.lower() == mado.repo.lower():
                return f
    return None


def launch(desktop: Path) -> bool:
    if shutil.which("gtk-launch"):
        return QProcess.startDetached("gtk-launch", [desktop.stem])[0]
    if shutil.which("gio"):
        return QProcess.startDetached("gio", ["launch", str(desktop)])[0]
    return False
