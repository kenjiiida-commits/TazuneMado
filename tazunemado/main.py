"""たずね窓（TazuneMado）
Ubuntuの困りごとを日本語で聞くと、パソコンの中のAI（LM Studio）が答え、
必要なコマンドをボタン1つで実行できる相談役ソフト。
"""
from __future__ import annotations

import html
import os
import platform
import re
import shutil
import sys
import time
from pathlib import Path

from PySide6.QtCore import QUrl, QBuffer, QByteArray, QIODevice, QProcess, QProcessEnvironment, QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase, QGuiApplication, QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QSplitter, QTabWidget,
    QTextBrowser, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QTextEdit, QVBoxLayout, QWidget,
)

from . import (__version__, backends, cmddict, consult, gui_bridge, health, history, llm, madoseries, news, pcfeatures,
               recipes, safety, simulate, solved, voice)

APP_NAME = "たずね窓"
DEFAULT_URL = "http://localhost:1234/v1"

QUICK_QUESTIONS = [
    "USBメモリを差しても出てこない",
    "音が出ない",
    "Wi-Fiがつながらない・遅い",
    "ディスクの空き容量を知りたい",
    "Windowsの「タスクマネージャー」はどこ？",
    "Ubuntuを最新の状態にしたい",
    "このパソコンの部品（CPU・メモリ）を知りたい",
    "日本語入力ができない",
]

SYSTEM_PROMPT = """あなたは「たずね窓」という、Ubuntuの相談役です。相手はWindowsからUbuntuに来たばかりの初心者です。

## 答え方のルール
- 日本語で、やさしく短く答える。専門用語には一言の説明を添える。
- あいさつ・自己紹介・「Windowsから来られたのですね」のような前置きは書かず、すぐ本題に入る。{tone}
- パソコンで実行するコマンドは、必ず ```bash のコードブロックに入れる。1つのブロックには1つの作業だけを入れる。
- ブロックの直前に「何をするコマンドか」を1行で書く。ユーザーはブロックごとに「実行」ボタンを押せる。
- まず状態を調べるだけのコマンドを出し、結果を見てから直す手順を出す。いきなり変更するコマンドを出さない。
- 管理者の権限が必要なときは sudo を付ける。apt には -y を付ける。
- nano・top・less のような画面を占有するコマンドは使わない。journalctl や systemctl には --no-pager を付ける。ping には -c 4 を付ける。
- ファイルを消す・設定を変えるなどの操作は、何が変わるかを書く。rm -rf / や mkfs のような取り返しのつかないコマンドは出さない。
- 設定やファイルを変えるコマンドを出したら、そのすぐあとに「元に戻す方法」を必ず書く。戻すコマンドがあれば、それも ```bash のブロックに入れる。
- 「設定」アプリなど画面の操作でできることは、その手順も書く（例：右上のメニュー →「設定」→「サウンド」）。
- Windowsの機能をたずねられたら、Ubuntuで同じことをする方法やソフトを紹介する。
- ユーザーが【実行結果】を送ってきたら、その内容を読んで、わかったことと次にすることを示す。
- ほかの「〜窓」（くみ窓など）から【くみ窓の健康診断】のような結果が送られてきたら、問題のある項目を先に、わかりやすく説明し、必要なら次にすることを示す。問題がなければ、そう伝える。
- 画像（画面の写真）が送られてきたら、写っているエラー文や設定の内容を読み取って、何が起きているかを説明してから答える。
- わからないことを推測で断定しない。

{winmap}
{mado}
{news}
{pcinfo}"""

WINDOWS_MAP = """## Windowsの言葉とUbuntuの対応（Windowsの言葉で聞かれたら、これで言いかえて案内する）
- タスクマネージャー → 「システムモニター」または「リソース」アプリ
- エクスプローラー → 「ファイル」アプリ
- コントロールパネル／Windowsの設定 → 「設定」アプリ
- スタートメニュー → 画面左下のアプリ一覧ボタン（または Super キー）
- タスクバー → 画面左のドック
- メモ帳 → 「テキストエディター」
- Windows Update → 「ソフトウェアの更新」アプリ
- Microsoft Store → 「App Center（アプリセンター）」
- コマンドプロンプト／PowerShell → 「端末」（Ctrl+Alt+T）
- Snipping Tool → PrtSc キー（スクリーンショット）
- デバイスマネージャー → くみ窓、または lspci・lsusb コマンド
- ディスクの管理 → 「ディスク」アプリ
- .exe のインストーラー → Ubuntuでは apt・snap・DEBファイル（DEBは いれ窓 で入れられる）
"""

ZUNDA_TONE = "\n- 語尾を「〜のだ」「〜なのだ」にして、ずんだもんのように話す。ただし手順やコマンドの正確さを何より優先する。"


# ---------------------------------------------------------------- パソコン情報
def pc_info() -> str:
    lines = []
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                lines.append("OS: " + line.split("=", 1)[1].strip('"'))
    except OSError:
        pass
    lines.append("カーネル: " + platform.release())
    desk = os.environ.get("XDG_CURRENT_DESKTOP", "")
    sess = os.environ.get("XDG_SESSION_TYPE", "")
    if desk or sess:
        lines.append(f"デスクトップ: {desk}（{sess}）")
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                lines.append("CPU: " + line.split(":", 1)[1].strip())
                break
    except OSError:
        pass
    try:
        kb = int(Path("/proc/meminfo").read_text().split()[1])
        lines.append(f"メモリ: 約{round(kb / 1024 / 1024)}GB")
    except (OSError, ValueError, IndexError):
        pass
    return "\n".join(lines)


def build_system_prompt(include_pc: bool, zunda: bool = False, features: list | None = None,
                        news_text: str = "") -> str:
    info = ""
    if include_pc:
        info = "\n## 相手のパソコン\n" + pc_info()
        if features:
            info += "\n" + pcfeatures.as_prompt(features)
    return SYSTEM_PROMPT.format(pcinfo=info, mado=madoseries.prompt_section(), winmap=WINDOWS_MAP, news=news_text,
                                tone=ZUNDA_TONE if zunda else "")


# ---------------------------------------------------------------- 返事の分解
_CODE_RE = re.compile(r"```[ \t]*([\w+.-]*)[^\n]*\n(.*?)(```|\Z)", re.S)
SHELL_LANGS = {"", "bash", "sh", "shell", "zsh", "console", "terminal", "shell-session"}


def split_reply(text: str) -> list[tuple]:
    """返事を「文章」「コマンド」「その他のコード」に分ける。"""
    parts: list[tuple] = []
    pos = 0
    for m in _CODE_RE.finditer(text):
        before = text[pos:m.start()].strip()
        if before:
            parts.append(("text", before))
        lang = m.group(1).lower()
        body = m.group(2).rstrip("\n")
        if lang in SHELL_LANGS:
            cmd_lines = []
            for ln in body.splitlines():
                ln = re.sub(r"^\s*\$\s+", "", ln)  # 先頭の「$ 」を取る
                cmd_lines.append(ln)
            cmd = "\n".join(cmd_lines).strip()
            if cmd:
                parts.append(("cmd", cmd))
        else:
            parts.append(("code", lang, body))
        pos = m.end()
    rest = text[pos:].strip()
    if rest:
        parts.append(("text", rest))
    return parts


_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\r(?!\n)")


def clean_output(s: str) -> str:
    return _ANSI_RE.sub("", s)


def shorten_for_ai(s: str, limit: int = 3000) -> str:
    if len(s) <= limit:
        return s
    head, tail = s[: limit // 3], s[-(limit * 2 // 3):]
    return f"{head}\n…（途中 {len(s) - limit} 文字を省略）…\n{tail}"


# ---------------------------------------------------------------- 画像
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")


def image_to_data_url(img: QImage, max_side: int = 1280) -> str:
    """AIに送るために、大きすぎる画像を縮めてJPEGにする（速さのため）。"""
    if max(img.width(), img.height()) > max_side:
        img = img.scaled(max_side, max_side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if img.hasAlphaChannel():
        img = img.convertToFormat(QImage.Format_RGB888)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "JPEG", 85)
    return "data:image/jpeg;base64," + bytes(data.toBase64()).decode("ascii")


def data_url_to_pixmap(url: str) -> QPixmap:
    pm = QPixmap()
    pm.loadFromData(QByteArray.fromBase64(url.split(",", 1)[1].encode("ascii")))
    return pm


def build_api_messages(hist: list[dict]) -> list[dict]:
    """履歴をAIに送る形にする。画像は最後の1枚だけ送り、古い画像は「画像あり」の文字にする（速さのため）。"""
    last_img = max((i for i, m in enumerate(hist) if m.get("image")), default=-1)
    out = []
    for i, m in enumerate(hist):
        text = m["content"]
        if m.get("image") and i == last_img:
            out.append({"role": m["role"], "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": m["image"]}},
            ]})
        else:
            if m.get("image"):
                text += "\n（このとき画面の画像も見せました）"
            out.append({"role": m["role"], "content": text})
    return out


def add_to_last_text(msg: dict, extra: str):
    if isinstance(msg["content"], list):
        msg["content"][0]["text"] += extra
    else:
        msg["content"] += extra


# ---------------------------------------------------------------- 端末で開く
def open_in_terminal(cmd: str) -> bool:
    script = f"{cmd}\necho\nread -r -p 'Enterキーで閉じます…' _"
    candidates = [
        ("ptyxis", ["--", "bash", "-c", script]),
        ("gnome-terminal", ["--", "bash", "-c", script]),
        ("kgx", ["-e", f"bash -c {shlex_quote(script)}"]),
        ("konsole", ["-e", "bash", "-c", script]),
        ("xfce4-terminal", ["-x", "bash", "-c", script]),
        ("x-terminal-emulator", ["-e", "bash", "-c", script]),
        ("xterm", ["-e", "bash", "-c", script]),
    ]
    for prog, args in candidates:
        if shutil.which(prog):
            return QProcess.startDetached(prog, args)[0]
    return False


def shlex_quote(s: str) -> str:
    import shlex
    return shlex.quote(s)


# ---------------------------------------------------------------- コマンドカード
class CommandCard(QFrame):
    send_result = Signal(str)

    def __init__(self, cmd: str, settings: QSettings, is_undo: bool = False, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.proc: QProcess | None = None
        self.output = ""
        self.used_root = False
        self.is_undo = is_undo
        self.ran_level = ""
        self.setObjectName("undocard" if is_undo else "cmdcard")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        if is_undo:
            u = QLabel("↩ これは<b>元に戻すとき</b>に使うコマンドです。必要になったときだけ実行してください。")
            u.setWordWrap(True)
            u.setObjectName("undonote")
            lay.addWidget(u)

        self.badge = QLabel()
        self.badge.setObjectName("badge")
        lay.addWidget(self.badge)

        self.edit = QPlainTextEdit(cmd)
        self.edit.setObjectName("cmdedit")
        self.edit.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.edit.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        lines = max(1, min(8, cmd.count("\n") + 1))
        self.edit.setFixedHeight(18 * lines + 18)
        self.edit.setToolTip("必要ならここで書き直してから実行できます")
        self.edit.textChanged.connect(self.update_verdict)
        lay.addWidget(self.edit)

        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setObjectName("note")
        lay.addWidget(self.note)

        row = QHBoxLayout()
        self.run_btn = QPushButton("▶ 実行")
        self.run_btn.setObjectName("runbtn")
        self.run_btn.clicked.connect(self.on_run)
        self.term_btn = QPushButton("端末で実行")
        self.term_btn.setToolTip("Ubuntuの端末（ターミナル）を開いて、そこで実行します")
        self.term_btn.clicked.connect(self.on_terminal)
        self.copy_btn = QPushButton("コピー")
        self.copy_btn.clicked.connect(self.on_copy)
        self.mean_btn = QPushButton("📖 意味")
        self.mean_btn.setToolTip("このコマンドを部品ごとに説明します（コマンド辞典）")
        self.mean_btn.clicked.connect(self.toggle_meaning)
        self.sim_btn = QPushButton("🔍 試しに確かめる")
        self.sim_btn.setToolTip("本当には実行せずに、入る部品や消えるファイルを先に確かめます")
        self.sim_btn.clicked.connect(self.on_simulate)
        self.sim_proc: QProcess | None = None
        self.stop_btn = QPushButton("■ 止める")
        self.stop_btn.clicked.connect(self.on_stop)
        self.stop_btn.hide()
        for b in (self.run_btn, self.mean_btn, self.sim_btn, self.term_btn, self.copy_btn, self.stop_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        self.meaning = QLabel()
        self.meaning.setObjectName("meaning")
        self.meaning.setWordWrap(True)
        self.meaning.setTextFormat(Qt.RichText)
        self.meaning.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.meaning.linkActivated.connect(self.on_meaning_link)
        self.meaning.hide()
        lay.addWidget(self.meaning)
        self.meaning_links = LinkMap()

        self.out_box = QPlainTextEdit()
        self.out_box.setObjectName("outbox")
        self.out_box.setReadOnly(True)
        self.out_box.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.out_box.setFixedHeight(160)
        self.out_box.hide()
        lay.addWidget(self.out_box)

        res_row = QHBoxLayout()
        self.status = QLabel()
        self.status.setObjectName("runstatus")
        self.show_btn = QPushButton("この結果をAIに見せる →")
        self.show_btn.setObjectName("showbtn")
        self.show_btn.clicked.connect(self.on_send_result)
        self.show_btn.hide()
        self.undo_btn = QPushButton("↩ 元に戻す")
        self.undo_btn.setToolTip("このコマンドで変わったところを元に戻す方法を、AIにたずねます")
        self.undo_btn.clicked.connect(self.on_undo)
        self.undo_btn.hide()
        self.status.hide()
        res_row.addWidget(self.status, 1)
        res_row.addWidget(self.undo_btn)
        res_row.addWidget(self.show_btn)
        lay.addLayout(res_row)

        self.update_verdict()

    def command(self) -> str:
        return self.edit.toPlainText().strip()

    def update_verdict(self):
        v = safety.check(self.command())
        self.verdict = v
        self.badge.setText(v.label + (f"　— {v.reason}" if v.reason and v.level != safety.NORMAL else ""))
        self.badge.setStyleSheet(
            f"QLabel#badge {{ color: white; background: {v.color}; border-radius: 4px; padding: 2px 8px; }}")
        notes = []
        if v.level == safety.BLOCK and v.note:
            notes.append(v.note)
        if v.interactive:
            notes.append("画面を占有するコマンドなので、ここでは動かせません。「端末で実行」を使ってください。")
        if v.note and v.level != safety.BLOCK:
            notes.append(v.note)
        self.note.setText("\n".join(notes))
        self.note.setVisible(bool(notes))
        running = self.proc is not None
        if hasattr(self, "sim_btn"):
            self.sim_btn.setVisible(v.level != safety.BLOCK and simulate.plan(self.command()) is not None)
        self.run_btn.setEnabled(not running and v.level != safety.BLOCK and not v.interactive)
        self.term_btn.setEnabled(not running and v.level != safety.BLOCK)

    # ---- ボタン
    def on_copy(self):
        QGuiApplication.clipboard().setText(self.command())
        self.status.setText("コピーしました")
        self.status.show()

    def on_terminal(self):
        if not self.confirm():
            return
        if not open_in_terminal(self.command()):
            QMessageBox.warning(self, APP_NAME, "端末ソフトが見つかりませんでした。")

    def confirm(self) -> bool:
        v = self.verdict
        if v.level == safety.CAUTION:
            r = QMessageBox.question(
                self, APP_NAME,
                f"このコマンドはファイルや設定を変える可能性があります。\n\n{self.command()}\n\n実行しますか？")
            return r == QMessageBox.Yes
        if v.level == safety.ADMIN:
            r = QMessageBox.question(
                self, APP_NAME,
                "このコマンドは管理者の権限で実行します。\n"
                "このあとパスワードを聞かれたら、Ubuntuにログインするときのパスワードを入れてください。\n\n"
                f"{self.command()}\n\n実行しますか？")
            return r == QMessageBox.Yes
        return True

    def on_run(self):
        if self.proc is not None or not self.confirm():
            return
        cmd = self.command()
        v = self.verdict
        env = QProcessEnvironment.systemEnvironment()
        for k, val in {"PAGER": "cat", "SYSTEMD_PAGER": "", "GIT_PAGER": "cat",
                       "DEBIAN_FRONTEND": "noninteractive", "TERM": "dumb", "NO_COLOR": "1"}.items():
            env.insert(k, val)

        self.proc = QProcess(self)
        self.proc.setProcessEnvironment(env)
        self.proc.setWorkingDirectory(str(Path.home()))
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self.on_ready)
        self.proc.finished.connect(self.on_finished)
        self.proc.errorOccurred.connect(self.on_error)

        self.used_root = v.needs_root
        self.ran_level = v.level
        if v.needs_root:
            if not shutil.which("pkexec"):
                QMessageBox.warning(self, APP_NAME, "pkexec が見つからないため、管理者実行ができません。\n「端末で実行」を使ってください。")
                self.proc = None
                return
            inner = safety.strip_sudo(cmd)
            self.proc.start("pkexec", ["env", "DEBIAN_FRONTEND=noninteractive", "PAGER=cat",
                                       "SYSTEMD_PAGER=", f"HOME={Path.home()}", "bash", "-c", inner])
        else:
            self.proc.start("bash", ["-c", cmd])
        self.proc.closeWriteChannel()

        self.output = ""
        self.out_box.clear()
        self.out_box.show()
        self.show_btn.hide()
        self.status.setText("実行中…")
        self.status.show()
        self.run_btn.hide()
        self.stop_btn.show()
        self.edit.setReadOnly(True)
        self.update_verdict()

        limit = int(self.settings.value("timeout", 180)) * (5 if v.needs_root else 1)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.on_timeout)
        self.timer.start(limit * 1000)

    def on_ready(self):
        if not self.proc:
            return
        data = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        data = clean_output(data)
        self.output += data
        if len(self.output) > 200_000:
            self.output = self.output[-200_000:]
        self.out_box.moveCursor(self.out_box.textCursor().MoveOperation.End)
        self.out_box.insertPlainText(data)
        self.out_box.ensureCursorVisible()

    def on_stop(self):
        if self.proc:
            self.timed_out = False
            self.proc.terminate()
            QTimer.singleShot(2000, lambda: self.proc and self.proc.kill())

    def on_timeout(self):
        if self.proc:
            self.output += "\n（時間切れのため止めました）"
            self.proc.kill()

    def on_error(self, err):
        if err == QProcess.FailedToStart:
            self.status.setText("コマンドを開始できませんでした")
            self.status.show()
            self._reset()

    def on_finished(self, code, status):
        self.on_ready()
        if hasattr(self, "timer"):
            self.timer.stop()
        if status == QProcess.CrashExit:
            msg = "途中で止めました"
        elif self.used_root and code == 126:
            msg = "パスワード入力がキャンセルされました"
        elif self.used_root and code == 127 and not self.output.strip():
            msg = "管理者の権限が得られませんでした（パスワード違いなど）"
        elif code == 0:
            msg = "✔ 終わりました（成功）"
        else:
            msg = f"✖ 終わりました（エラー：終了コード {code}）"
        self.exit_code = code
        self.exit_msg = msg
        if not self.output.strip():
            self.out_box.setPlainText("（表示された文字はありません）")
        self.status.setText(msg)
        self.show_btn.show()
        if code == 0 and status != QProcess.CrashExit and not self.is_undo \
                and self.ran_level in (safety.CAUTION, safety.ADMIN):
            self.undo_btn.show()
        self._reset()
        if self.settings.value("auto_send", False, type=bool):
            self.on_send_result()

    def _reset(self):
        self.proc = None
        self.stop_btn.hide()
        self.run_btn.show()
        self.run_btn.setText("▶ もう一度実行")
        self.edit.setReadOnly(False)
        self.update_verdict()

    def on_send_result(self):
        out = shorten_for_ai(self.output.strip() or "（出力なし）")
        text = (f"【実行結果】\nコマンド:\n```bash\n{self.command()}\n```\n"
                f"結果: {getattr(self, 'exit_msg', '')}\n出力:\n```\n{out}\n```\n"
                "この結果から、わかったことと次にすることを教えてください。")
        self.show_btn.setEnabled(False)
        self.show_btn.setText("AIに見せました")
        self.send_result.emit(text)


    # 辞典を開く方法（MainWindow が入れる）
    dict_opener = None

    def toggle_meaning(self):
        if self.meaning.isVisible():
            self.meaning.hide()
            self.mean_btn.setText("📖 意味")
            return
        self.meaning_links = LinkMap()
        self.meaning.setText(cmddict.explain_html(self.command(), self.meaning_links) +
                             f"<p><a href='{self.meaning_links('dict', self.command())}'>📖 コマンド辞典で開く</a></p>")
        self.meaning.show()
        self.mean_btn.setText("📖 意味を閉じる")

    def on_meaning_link(self, href: str):
        act = self.meaning_links.get(QUrl(href))
        if act and CommandCard.dict_opener:
            kind, value = act
            CommandCard.dict_opener(entry=value if kind == "entry" else "", explain=value if kind == "dict" else "")

    def on_simulate(self):
        script = simulate.plan(self.command())
        if not script or self.sim_proc is not None or self.proc is not None:
            return
        self.sim_out = ""
        self.sim_proc = QProcess(self)
        self.sim_proc.setProcessChannelMode(QProcess.MergedChannels)
        self.sim_proc.readyReadStandardOutput.connect(
            lambda: setattr(self, "sim_out", self.sim_out + bytes(self.sim_proc.readAllStandardOutput()).decode("utf-8", "replace")))
        self.sim_proc.finished.connect(self.on_sim_done)
        self.sim_proc.start("bash", ["-c", script])
        self.sim_proc.closeWriteChannel()
        self.sim_btn.setEnabled(False)
        self.status.setText("🔍 試しに確かめています…（本当には実行しません）")
        self.status.show()

    def on_sim_done(self, *_):
        if self.sim_proc:
            self.sim_out += bytes(self.sim_proc.readAllStandardOutput()).decode("utf-8", "replace")
        self.sim_proc = None
        self.sim_btn.setEnabled(True)
        summary = simulate.summarize(self.sim_out)
        self.out_box.setPlainText("【試しに確かめた結果（まだ実行していません）】\n" + summary +
                                  "\n\n――― くわしい表示 ―――\n" + clean_output(self.sim_out.strip()))
        self.out_box.show()
        self.status.setText("🔍 確かめました。よければ「▶ 実行」を押してください")

    def on_undo(self):
        out = shorten_for_ai(self.output.strip() or "（出力なし）", 1500)
        text = (f"【元に戻したい】\n次のコマンドを実行しましたが、元に戻したいです。\nコマンド:\n```bash\n{self.command()}\n```\n"
                f"結果: {getattr(self, 'exit_msg', '')}\n出力:\n```\n{out}\n```\n"
                "元に戻すコマンドを教えてください。完全には戻せない場合や、戻すと困ることがある場合は、それも教えてください。")
        self.undo_btn.setEnabled(False)
        self.undo_btn.setText("戻し方をたずねました")
        self.send_result.emit(text)


class CodeCard(QFrame):
    """コマンド以外のコード（設定ファイルの中身など）。コピーだけできる。"""

    def __init__(self, lang: str, body: str, parent=None):
        super().__init__(parent)
        self.setObjectName("codecard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        head = QHBoxLayout()
        head.addWidget(QLabel(lang or "テキスト"))
        head.addStretch(1)
        b = QPushButton("コピー")
        b.clicked.connect(lambda: QGuiApplication.clipboard().setText(body))
        head.addWidget(b)
        lay.addLayout(head)
        lbl = QLabel(body)
        lbl.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lbl.setWordWrap(True)
        lay.addWidget(lbl)


def md_label(text: str) -> QLabel:
    lbl = QLabel()
    lbl.setTextFormat(Qt.MarkdownText)
    lbl.setText(text)
    lbl.setWordWrap(True)
    lbl.setOpenExternalLinks(True)
    lbl.setTextInteractionFlags(Qt.TextBrowserInteraction)
    lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    return lbl


# ---------------------------------------------------------------- 吹き出し
class UserBubble(QFrame):
    def __init__(self, text: str, image: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("userbubble")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        if image:
            pic = QLabel()
            pm = data_url_to_pixmap(image)
            pic.setPixmap(pm.scaled(320, 220, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            lay.addWidget(pic)
        if text.startswith("📷"):
            lbl = QLabel(text)
        elif text.startswith("【健康診断】"):
            lbl = QLabel("🩺 パソコンの健康診断の結果をAIに見せました")
        elif text.startswith("【") and "】" in text[:30] and not text.startswith("【実行結果】") \
                and len(text) > 200:
            title = text[1:text.index("】")]
            body = [ln for ln in text[text.index("】") + 1:].splitlines() if ln.strip()][:4]
            lbl = QLabel(f"📨 {title}を受け取って相談しました\n" + "\n".join(body) + "\n…（全文をAIに見せました）")
        elif text.startswith("【元に戻したい】"):
            cmd = text.split("```bash\n", 1)[1].split("\n```", 1)[0] if "```bash\n" in text else ""
            lbl = QLabel("↩ 元に戻したい：\n" + cmd)
        elif text.startswith("【実行結果】"):
            first = text.split("\n出力:", 1)[0]
            shown = first.replace("```bash\n", "").replace("\n```", "")
            lbl = QLabel("📋 " + shown + "\n（出力をAIに見せました）")
        else:
            lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(lbl)


class MadoCard(QFrame):
    """答えに出てきた「〜窓」を開く／入手するカード。"""

    def __init__(self, mado: madoseries.Mado, parent=None):
        super().__init__(parent)
        self.setObjectName("madocard")
        self.mado = mado
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        desktop = madoseries.find_desktop(mado)
        info = QLabel(f"<b>🪟 {mado.name}</b>　{mado.purpose}")
        info.setWordWrap(True)
        lay.addWidget(info, 1)
        if desktop:
            b = QPushButton(f"{mado.name}を開く")
            b.setObjectName("runbtn")
            b.clicked.connect(lambda: madoseries.launch(desktop) or QMessageBox.warning(
                self, APP_NAME, f"{mado.name}を開けませんでした。"))
        else:
            b = QPushButton("ダウンロードページへ")
            hint = "まだ入っていません。ダウンロードしたDEBは、いれ窓でダブルクリックするだけで入れられます。"
            if mado.repo == "IreMado":
                hint = "まだ入っていません。ダウンロードしたDEBは、アプリセンターで開いて入れてください。"
            b.setToolTip(hint)
            info.setText(info.text() + f"<br><span style='color:#52606d'>{hint}</span>")
            b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(mado.url)))
        lay.addWidget(b)


class AssistantMessage(QFrame):
    send_result = Signal(str)
    speak_requested = Signal(str)
    solved_clicked = Signal(str, str)  # (質問, 答え)
    question = ""

    def __init__(self, settings: QSettings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setObjectName("aibubble")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(12, 8, 12, 10)
        self.lay.setSpacing(8)
        head = QLabel("🪟 たずね窓")
        head.setObjectName("aihead")
        self.lay.addWidget(head)
        self.live = md_label("考えています…")
        self.lay.addWidget(self.live)
        self.full = ""

    def set_live(self, full: str):
        self.full = full
        text, thinking = llm.visible_text(full)
        if not text:
            self.live.setText("考えています…" if not thinking else "じっくり考えています…")
        else:
            self.live.setText(text + ("\n\n（考えています…）" if thinking else ""))

    def show_thinking(self):
        if not llm.visible_text(self.full)[0]:
            self.live.setText("じっくり考えています…")

    def finalize(self, full: str, error: str = ""):
        self.full = full
        text, _ = llm.visible_text(full)
        self.live.hide()
        self.live.deleteLater()
        last_text = ""
        undo_mode = False
        for part in split_reply(text):
            if part[0] == "text":
                self.lay.addWidget(md_label(part[1]))
                last_text = part[1]
                # 「元に戻す方法」の見出しや文のあとのコマンドは、戻すとき用
                last_line = last_text.strip().splitlines()[-1] if last_text.strip() else ""
                undo_mode = any(w in last_line for w in ("元に戻す", "戻す方法", "戻すとき", "戻したいとき", "取り消す"))
            elif part[0] == "cmd":
                card = CommandCard(part[1], self.settings, is_undo=undo_mode)
                card.send_result.connect(self.send_result)
                self.lay.addWidget(card)
            else:
                self.lay.addWidget(CodeCard(part[1], part[2]))
        for mado in madoseries.mentioned(text):
            self.lay.addWidget(MadoCard(mado))
        panels = gui_bridge.panels_in(text) if gui_bridge.available() else []
        if panels:
            prow = QHBoxLayout()
            for panel in panels:
                pb = QPushButton(f"⚙ {gui_bridge.LABEL.get(panel, panel)}の設定を開く")
                pb.setObjectName("panelbtn")
                pb.clicked.connect(lambda _=False, p=panel: gui_bridge.open_panel(p))
                prow.addWidget(pb)
            prow.addStretch(1)
            self.lay.addLayout(prow)
        if text.strip():
            row = QHBoxLayout()
            if self.question and not text.startswith(("📋", "📌")):
                ok = QPushButton("👍 解決した")
                ok.setToolTip("この手順で解決したら押してください。似た相談のときに、この手順を先に出します")

                def on_ok(_=False, b=ok):
                    self.solved_clicked.emit(self.question, text)
                    b.setText("👍 記録しました")
                    b.setEnabled(False)
                ok.clicked.connect(on_ok)
                row.addWidget(ok)
            row.addStretch(1)
            sp = QPushButton("🔊 読み上げ")
            sp.setToolTip("VOICEVOXの声で読み上げます（VOICEVOXを起動しておいてください）")
            sp.clicked.connect(lambda: self.speak_requested.emit(text))
            row.addWidget(sp)
            self.lay.addLayout(row)
        if error:
            err = QLabel("⚠ " + error)
            err.setObjectName("errlabel")
            err.setWordWrap(True)
            self.lay.addWidget(err)
        elif not text.strip():
            self.lay.addWidget(QLabel("（返事が空でした。もう一度送ってみてください）"))


# ---------------------------------------------------------------- AIを探す
class FindWorker(QThread):
    found = Signal(object)  # backends.Found か None

    def __init__(self, mode: str, custom_url: str, parent=None):
        super().__init__(parent)
        self.mode, self.custom_url = mode, custom_url

    def run(self):
        self.found.emit(backends.find(self.mode, self.custom_url))


# ---------------------------------------------------------------- AIを準備する
class SetupDialog(QDialog):
    ready = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("AIを準備する - " + APP_NAME)
        self.proc: QProcess | None = None
        self.finder: FindWorker | None = None
        self.wait_count = 0
        lay = QVBoxLayout(self)
        title = QLabel("Ubuntu公式のAI「Gemma 4」をこのパソコンに入れます")
        title.setStyleSheet("font-size: 14pt; font-weight: bold; color: #2b4c7e;")
        lay.addWidget(title)
        free = backends.disk_free_gb()
        info = QLabel(
            "Ubuntuを作っているCanonical社が配布している、AIモデル入りのsnapです。\n"
            "ボタンを押してパスワードを入れるだけで、AIが入って自動でつながります。\n\n"
            "・ダウンロードは約6GBです。回線によっては20分以上かかります\n"
            "・途中で画面を閉じても、インストールは裏で続きます\n"
            f"・いまの空き容量：約{free:.0f}GB")
        info.setWordWrap(True)
        lay.addWidget(info)
        if free < 12:
            warn = QLabel("⚠ 空き容量が少なめです。12GB以上空けてからをおすすめします。")
            warn.setStyleSheet("color: #b71c1c;")
            lay.addWidget(warn)
        self.state = QLabel("")
        self.state.setWordWrap(True)
        lay.addWidget(self.state)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.hide()
        lay.addWidget(self.bar)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFixedHeight(110)
        self.log.setObjectName("outbox")
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.log.hide()
        lay.addWidget(self.log)
        row = QHBoxLayout()
        row.addStretch(1)
        self.start_btn = QPushButton("準備を始める")
        self.start_btn.setObjectName("sendbtn")
        self.start_btn.clicked.connect(self.start)
        self.close_btn = QPushButton("閉じる")
        self.close_btn.clicked.connect(self.reject)
        row.addWidget(self.start_btn)
        row.addWidget(self.close_btn)
        lay.addLayout(row)
        self.poll = QTimer(self)
        self.poll.setInterval(3000)
        self.poll.timeout.connect(self.on_poll)
        self.started_at = 0.0
        self.resize(560, 0)
        if not shutil.which("snap"):
            self.state.setText("⚠ このパソコンには snap がありません。Ubuntu以外のOSでは使えません。")
            self.start_btn.setEnabled(False)
        elif backends.snap_installed():
            self.state.setText("✔ Ubuntu公式AIはもう入っています。「準備を始める」で起動を確かめます。")

    def start(self):
        self.start_btn.setEnabled(False)
        self.bar.show()
        self.started_at = time.monotonic()
        if backends.snap_installed():
            self.wait_for_server()
            return
        if not shutil.which("pkexec"):
            self.fail("pkexec がないため、ここからは入れられません。端末で「sudo snap install gemma4」を実行してください。")
            return
        self.state.setText("パスワードを入れてください。そのあとダウンロードが始まります…")
        self.log.show()
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self.on_output)
        self.proc.finished.connect(self.on_installed)
        self.proc.start("pkexec", ["snap", "install", backends.SNAP_NAME])
        self.poll.start()

    def on_output(self):
        data = clean_output(bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace"))
        if data.strip():
            self.log.appendPlainText(data.strip())

    def elapsed(self) -> str:
        sec = int(time.monotonic() - self.started_at)
        return f"{sec // 60}分{sec % 60:02d}秒"

    def on_poll(self):
        if self.proc is not None:
            line = backends.snap_progress_line()
            self.state.setText(f"インストール中…（{self.elapsed()}）\n{line}" if line
                               else f"インストール中…（{self.elapsed()}）")
        else:
            self.check_server()

    def on_installed(self, code, _status):
        self.on_output()
        self.proc = None
        self.poll.stop()
        if code == 126:
            self.fail("パスワード入力がキャンセルされました。")
        elif code != 0:
            self.fail(f"インストールに失敗しました（終了コード {code}）。下の表示を確認してください。")
        else:
            self.log.appendPlainText("インストールが終わりました。")
            self.wait_for_server()

    def wait_for_server(self):
        self.wait_count = 0
        self.state.setText("AIを起動しています…（はじめは数分かかることがあります）")
        self.poll.start()
        self.check_server()

    def check_server(self):
        if self.finder is not None:
            return
        self.wait_count += 1
        if self.wait_count > 200:  # 約10分
            self.poll.stop()
            self.fail("AIの起動を確かめられませんでした。パソコンを再起動してから、もう一度お試しください。")
            return
        self.state.setText(f"AIを起動しています…（{self.elapsed()}）")
        self.finder = FindWorker(backends.SNAP, "", self)
        self.finder.found.connect(self.on_found)
        self.finder.start()

    def on_found(self, found):
        self.finder = None
        if found is None or not found.models:
            return
        self.poll.stop()
        self.bar.hide()
        self.state.setText(f"✔ 準備ができました！（AIモデル：{found.models[0]}）\nさっそく相談してみてください。")
        self.close_btn.setText("使い始める")
        self.ready.emit(found)

    def fail(self, msg: str):
        self.bar.hide()
        self.state.setText("⚠ " + msg)
        self.start_btn.setEnabled(True)
        self.start_btn.setText("もう一度試す")

    def reject(self):
        self.poll.stop()
        super().reject()


# ---------------------------------------------------------------- コマンド辞典
class LinkMap:
    """HTMLのリンクに、コマンドを番号で持たせる（日本語や | を含んでいても安全）。"""

    def __init__(self):
        self.items: list[tuple[str, str]] = []

    def __call__(self, kind: str, value: str) -> str:
        self.items.append((kind, value))
        return f"act:{len(self.items) - 1}"

    def get(self, url: QUrl) -> tuple[str, str] | None:
        t = url.toString()
        if t.startswith("act:"):
            try:
                return self.items[int(t[4:])]
            except (ValueError, IndexError):
                return None
        return None


class CommandDictDialog(QDialog):
    try_command = Signal(str)
    ask_ai = Signal(str)

    def __init__(self, parent=None, entry: str = "", explain: str = ""):
        super().__init__(parent)
        self.setWindowTitle("コマンド辞典 - " + APP_NAME)
        self.links = LinkMap()
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)

        # 1) 辞典で引く
        t1 = QWidget()
        l1 = QVBoxLayout(t1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("ことばやコマンド名で探す（例：解凍、温度、容量、ls、apt）")
        self.search.textChanged.connect(self.fill_list)
        l1.addWidget(self.search)
        sp = QSplitter()
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self.show_current)
        sp.addWidget(self.list)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self.on_link)
        sp.addWidget(self.view)
        sp.setSizes([280, 600])
        l1.addWidget(sp, 1)
        self.tabs.addTab(t1, "📖 辞典で引く")

        # 2) コマンドの意味を調べる
        t2 = QWidget()
        l2 = QVBoxLayout(t2)
        l2.addWidget(QLabel("AIやClaudeが教えてくれたコマンドを貼ると、部品ごとに意味を説明します（実行はしません）。"))
        self.cmd_in = QPlainTextEdit()
        self.cmd_in.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.cmd_in.setPlaceholderText("例：sudo apt update && sudo apt full-upgrade -y")
        self.cmd_in.setFixedHeight(70)
        l2.addWidget(self.cmd_in)
        row = QHBoxLayout()
        b = QPushButton("📖 部品ごとに調べる")
        b.setObjectName("sendbtn")
        b.clicked.connect(self.do_explain)
        row.addWidget(b)
        b = QPushButton("▶ たずね窓で試す")
        b.setToolTip("安全チェックつきのコマンドカードにして、たずね窓の画面に出します")
        b.clicked.connect(lambda: self.cmd_in.toPlainText().strip() and self._try(self.cmd_in.toPlainText().strip()))
        row.addWidget(b)
        b = QPushButton("🤖 AIにくわしく聞く")
        b.clicked.connect(self.ask_explain)
        row.addWidget(b)
        row.addStretch(1)
        l2.addLayout(row)
        self.out = QTextBrowser()
        self.out.setOpenLinks(False)
        self.out.anchorClicked.connect(self.on_link)
        l2.addWidget(self.out, 1)
        self.tabs.addTab(t2, "🔎 コマンドの意味を調べる")

        bb = QPushButton("閉じる")
        bb.clicked.connect(self.reject)
        lay.addWidget(bb, 0, Qt.AlignRight)
        self.resize(940, 700)
        self.fill_list()
        if entry:
            self.show_entry(entry)
        if explain:
            self.cmd_in.setPlainText(explain)
            self.do_explain()

    def fill_list(self):
        q = self.search.text().strip()
        self.list.blockSignals(True)
        self.list.clear()
        if q:
            for e in cmddict.search(q):
                self._add_item(e)
        else:
            for cat in cmddict.categories():
                head = QListWidgetItem(f"■ {cat}")
                head.setFlags(Qt.NoItemFlags)
                f = head.font()
                f.setBold(True)
                head.setFont(f)
                self.list.addItem(head)
                for e in cmddict.ENTRIES:
                    if e.cat == cat:
                        self._add_item(e)
        self.list.blockSignals(False)
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole):
                self.list.setCurrentRow(i)
                self.show_current(self.list.item(i))
                break
        else:
            self.view.setHtml("<p>見つかりませんでした。ほかのことばで探すか、「コマンドの意味を調べる」に貼ってみてください。</p>")

    def _add_item(self, e):
        it = QListWidgetItem(f"  {e.name}　— {e.short}")
        it.setData(Qt.UserRole, e.name)
        self.list.addItem(it)

    def show_current(self, item, _prev=None):
        if item and item.data(Qt.UserRole):
            e = cmddict.lookup(item.data(Qt.UserRole))
            if e:
                self.links = LinkMap()
                self.view.setHtml(cmddict.entry_html(e, self.links))

    def show_entry(self, name: str):
        self.tabs.setCurrentIndex(0)
        self.search.clear()
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == name:
                self.list.setCurrentRow(i)
                self.list.scrollToItem(self.list.item(i))
                return

    def do_explain(self):
        cmd = self.cmd_in.toPlainText().strip()
        if not cmd:
            return
        self.tabs.setCurrentIndex(1)
        self.links = LinkMap()
        self.out.setHtml(cmddict.explain_html(cmd, self.links))

    def ask_explain(self):
        cmd = self.cmd_in.toPlainText().strip()
        if cmd:
            self.ask_ai.emit("このコマンドの意味を、部品ごとに、初心者にもわかるように教えてください。"
                             f"実行するとどうなるか、気をつけることもお願いします。\n```bash\n{cmd}\n```")
            self.accept()

    def _try(self, cmd: str):
        self.try_command.emit(cmd)
        self.accept()

    def on_link(self, url: QUrl):
        act = self.links.get(url)
        if not act:
            return
        kind, value = act
        if kind == "entry":
            self.show_entry(value)
        elif kind == "try":
            self._try(value)
        elif kind == "explain":
            self.cmd_in.setPlainText(value)
            self.do_explain()
        elif kind == "ask":
            self.ask_ai.emit(f"「{value}」コマンドについて、初心者にもわかるように教えてください。"
                             "よく使う場面と、使い方の例、気をつけることをお願いします。")
            self.accept()


# ---------------------------------------------------------------- ニュース
class NewsDialog(QDialog):
    ask = Signal(str)

    def __init__(self, data: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("今週のLinuxニュース - " + APP_NAME)
        outer = QVBoxLayout(self)
        head = QLabel(f"📰 <b>今週のLinuxニュース</b>（{data.get('updated', '')} に集めたもの）")
        outer.addWidget(head)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        lay = QVBoxLayout(body)
        for it in news.items(data):
            card = QFrame()
            card.setObjectName("newscard")
            cl = QVBoxLayout(card)
            cat = it.get("category", "")
            date = it.get("date", "")
            t = QLabel(f"<span style='color:#4a6fa5'>【{html.escape(cat)}】{html.escape(date)}</span>"
                       f"<br><b>{html.escape(it['title'])}</b>")
            t.setWordWrap(True)
            cl.addWidget(t)
            if it.get("summary"):
                sm = QLabel(it["summary"])
                sm.setWordWrap(True)
                cl.addWidget(sm)
            if it.get("beginner_tip"):
                tip = QLabel("💡 " + it["beginner_tip"])
                tip.setWordWrap(True)
                tip.setStyleSheet("color:#7a5a00;")
                cl.addWidget(tip)
            row = QHBoxLayout()
            if it.get("url"):
                lb = QPushButton("元の記事を開く")
                lb.clicked.connect(lambda _=False, u=it["url"]: QDesktopServices.openUrl(QUrl(u)))
                row.addWidget(lb)
            ab = QPushButton("AIにくわしく聞く")
            ab.setObjectName("showbtn")

            def on_ask(_=False, it=it):
                self.ask.emit("このLinuxのニュースについて、初心者にもわかるように教えてください。"
                              "私のパソコンに関係あるか、何かしたほうがいいことがあるかも教えてください。\n"
                              f"「{it['title']}」\n{it.get('summary', '')}\n{it.get('url', '')}")
                self.accept()
            ab.clicked.connect(on_ask)
            row.addWidget(ab)
            row.addStretch(1)
            cl.addLayout(row)
            lay.addWidget(card)
        lay.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        bb = QPushButton("閉じる")
        bb.clicked.connect(self.reject)
        outer.addWidget(bb, 0, Qt.AlignRight)
        self.resize(640, 640)


# ---------------------------------------------------------------- 履歴
class HistoryDialog(QDialog):
    open_session = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("相談の履歴 - " + APP_NAME)
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("ことばで探す（例：Wi-Fi、音、USB）")
        self.search.textChanged.connect(self.reload)
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _: self.on_open())
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.count = QLabel()
        row.addWidget(self.count, 1)
        b = QPushButton("削除")
        b.clicked.connect(self.on_delete)
        row.addWidget(b)
        b = QPushButton("開く")
        b.setObjectName("sendbtn")
        b.clicked.connect(self.on_open)
        row.addWidget(b)
        b = QPushButton("閉じる")
        b.clicked.connect(self.reject)
        row.addWidget(b)
        lay.addLayout(row)
        self.resize(560, 480)
        self.reload()

    def reload(self):
        self.list.clear()
        items = history.list_all(self.search.text().strip())
        for it in items:
            when = time.strftime("%m/%d %H:%M", time.localtime(it["updated"]))
            extra = f"（コマンド {it['commands']}回）" if it["commands"] else ""
            li = QListWidgetItem(f"{when}　{it['title']}{extra}")
            li.setData(Qt.UserRole, it["id"])
            self.list.addItem(li)
        if self.list.count():
            self.list.setCurrentRow(0)
        self.count.setText(f"{len(items)} 件" if items else "まだ履歴はありません")

    def _current(self) -> str | None:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def on_open(self):
        sid = self._current()
        if sid:
            self.open_session.emit(sid)
            self.accept()

    def on_delete(self):
        sid = self._current()
        if sid and QMessageBox.question(self, APP_NAME, "この相談を履歴から消しますか？") == QMessageBox.Yes:
            history.delete(sid)
            self.reload()


# ---------------------------------------------------------------- 設定
class SettingsDialog(QDialog):
    def __init__(self, settings: QSettings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("設定 - " + APP_NAME)
        form = QFormLayout(self)
        self.backend = QComboBox()
        for key, label in ((backends.AUTO, "自動で見つける（おすすめ）"),
                           (backends.SNAP, "Ubuntu公式AI（gemma4）"),
                           (backends.LMSTUDIO, "LM Studio"),
                           (backends.CUSTOM, "接続先を手で入力する")):
            self.backend.addItem(label, key)
        idx = self.backend.findData(settings.value("backend", backends.AUTO))
        self.backend.setCurrentIndex(max(0, idx))
        form.addRow("AIの接続先", self.backend)
        self.url = QLineEdit(settings.value("custom_url", DEFAULT_URL))
        self.url.setPlaceholderText("例：http://localhost:1234/v1")
        form.addRow("手入力の接続先", self.url)
        self.backend.currentIndexChanged.connect(
            lambda: self.url.setEnabled(self.backend.currentData() == backends.CUSTOM))
        self.url.setEnabled(self.backend.currentData() == backends.CUSTOM)
        setup = QPushButton("Ubuntu公式AIを準備する…")
        setup.clicked.connect(lambda: (self.reject(), parent.open_setup()))
        form.addRow("", setup)
        self.timeout = QSpinBox()
        self.timeout.setRange(10, 3600)
        self.timeout.setSuffix(" 秒")
        self.timeout.setValue(int(settings.value("timeout", 180)))
        form.addRow("コマンドの時間切れ", self.timeout)
        self.auto = QCheckBox("コマンドの実行結果を自動でAIに見せる")
        self.auto.setChecked(settings.value("auto_send", False, type=bool))
        form.addRow(self.auto)
        self.pc = QCheckBox("パソコンの情報（OS・CPU・メモリ）をAIに伝える")
        self.pc.setChecked(settings.value("include_pc", True, type=bool))
        form.addRow(self.pc)
        self.fast = QCheckBox("考えずにすぐ答える（Qwen3などの「考えるモデル」が速くなります）")
        self.fast.setChecked(settings.value("no_think", True, type=bool))
        form.addRow(self.fast)
        vh = QLabel("<b>読み上げ（VOICEVOX）</b>")
        form.addRow(vh)
        self.voice = QComboBox()
        saved = settings.value("voice_label", voice.DEFAULT_SPEAKER)
        try:
            speakers = voice.list_speakers()
        except Exception:  # noqa: BLE001
            speakers = []
        if speakers:
            for label, sid in speakers:
                self.voice.addItem(label, sid)
            idx = self.voice.findText(saved)
            self.voice.setCurrentIndex(max(0, idx))
        else:
            self.voice.addItem(saved, int(settings.value("voice_id", 3)))
            self.voice.setEnabled(False)
            self.voice.setToolTip("VOICEVOXを起動すると、声を選べます")
        form.addRow("声", self.voice)
        if not speakers:
            form.addRow("", QLabel("※ VOICEVOXを起動してから設定を開くと、声を選べます"))
        self.auto_speak = QCheckBox("AIの答えを自動で読み上げる")
        self.auto_speak.setChecked(settings.value("auto_speak", False, type=bool))
        form.addRow(self.auto_speak)
        self.news_on = QCheckBox("週に一度のLinuxニュースを読み込む（AIの知識の古さを補います）")
        self.news_on.setChecked(settings.value("news_enabled", True, type=bool))
        form.addRow(self.news_on)
        self.zunda = QCheckBox("AIの話し方をずんだもん風にする（〜なのだ）")
        self.zunda.setChecked(settings.value("zunda_tone", False, type=bool))
        form.addRow(self.zunda)
        note = QLabel("※ AIはこのパソコンの中で動くので、会話がネットに送られることはありません。")
        note.setWordWrap(True)
        form.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.setMinimumWidth(560)
        self.adjustSize()

    def save(self):
        self.settings.setValue("voice_label", self.voice.currentText())
        self.settings.setValue("voice_id", self.voice.currentData())
        self.settings.setValue("auto_speak", self.auto_speak.isChecked())
        self.settings.setValue("zunda_tone", self.zunda.isChecked())
        self.settings.setValue("news_enabled", self.news_on.isChecked())
        self.settings.setValue("backend", self.backend.currentData())
        self.settings.setValue("custom_url", self.url.text().strip() or DEFAULT_URL)
        self.settings.setValue("timeout", self.timeout.value())
        self.settings.setValue("auto_send", self.auto.isChecked())
        self.settings.setValue("include_pc", self.pc.isChecked())
        self.settings.setValue("no_think", self.fast.isChecked())
        self.accept()


# ---------------------------------------------------------------- 入力欄
class InputBox(QTextEdit):
    submit = Signal()
    image_given = Signal(QImage)

    @staticmethod
    def _image_from(source) -> QImage | None:
        if source.hasImage():
            img = QImage(source.imageData())
            if not img.isNull():
                return img
        if source.hasUrls():
            for u in source.urls():
                path = u.toLocalFile()
                if path.lower().endswith(IMAGE_EXTS):
                    img = QImage(path)
                    if not img.isNull():
                        return img
        return None

    def canInsertFromMimeData(self, source):
        return self._image_from(source) is not None or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        img = self._image_from(source)
        if img is not None:
            self.image_given.emit(img)  # 画像は文字として入れず、添付にする
            return
        super().insertFromMimeData(source)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not (e.modifiers() & Qt.ShiftModifier):
            # 日本語の変換中のEnterは確定に使われるので、ここには来ない
            self.submit.emit()
            return
        super().keyPressEvent(e)


STYLE = """
QMainWindow, QWidget#central { background: #eef2f6; }
QWidget { color: #1f2933; }
QScrollArea, QWidget#chat { background: #eef2f6; border: none; }
QFrame#userbubble { background: #d6ecff; border-radius: 12px; }
QFrame#aibubble { background: #ffffff; border: 1px solid #d4dbe3; border-radius: 12px; }
QLabel#aihead { color: #4a6fa5; font-weight: bold; }
QFrame#cmdcard { background: #f7f9fb; border: 1px solid #c9d3de; border-radius: 8px; }
QFrame#undocard { background: #fbf7ee; border: 1px dashed #c9a85a; border-radius: 8px; }
QLabel#undonote { color: #7a5a00; }
QPushButton#panelbtn { background: #eef3fb; border: 1px solid #90a9cf; }
QLabel#features { background: #fffbea; border: 1px solid #e6d58a; border-radius: 8px; padding: 8px; }
QFrame#newsbox { background: #f3f7fc; border: 1px solid #b9cbe4; border-radius: 8px; }
QFrame#newscard { background: #ffffff; border: 1px solid #d4dbe3; border-radius: 8px; }
QPushButton#newsitem { background: transparent; border: none; text-align: left; color: #1f4e8c; padding: 2px 4px; }
QPushButton#newsitem:hover { text-decoration: underline; }
QLabel#meaning { background: #f4f8fd; border: 1px solid #c5d6ec; border-radius: 6px; padding: 6px; }
QFrame#madocard { background: #eef6ee; border: 1px solid #a5d6a7; border-radius: 8px; }
QFrame#codecard { background: #f7f9fb; border: 1px dashed #c9d3de; border-radius: 8px; }
QPlainTextEdit#cmdedit { background: #1e2530; color: #e8f0f8; border-radius: 6px; padding: 4px; }
QPlainTextEdit#outbox { background: #101418; color: #cfe3cf; border-radius: 6px; }
QLabel#note { color: #8a5a00; }
QLabel#errlabel { color: #b71c1c; }
QPushButton { background: #ffffff; border: 1px solid #b8c4d0; border-radius: 6px; padding: 5px 12px; }
QPushButton:hover { background: #e8f1fb; }
QPushButton:disabled { color: #9aa5b1; background: #f0f2f4; }
QPushButton#runbtn { background: #2e7d32; color: white; border: none; font-weight: bold; }
QPushButton#runbtn:disabled { background: #a5b8a6; }
QPushButton#showbtn { background: #1565c0; color: white; border: none; }
QPushButton#showbtn:disabled { background: #90a4ba; }
QPushButton#sendbtn { background: #1565c0; color: white; border: none; font-weight: bold; padding: 8px 18px; }
QPushButton#sendbtn:disabled { background: #90a4ba; }
QPushButton#chip { background: #ffffff; border: 1px solid #9fb3c8; border-radius: 14px; padding: 6px 12px; text-align: left; }
QTextEdit#input { background: white; border: 1px solid #b8c4d0; border-radius: 8px; padding: 4px; }
QLabel#welcometitle { font-size: 20pt; font-weight: bold; color: #2b4c7e; }
QLabel#status { color: #52606d; }
"""


# ---------------------------------------------------------------- メイン画面
class MainWindow(QMainWindow):
    def __init__(self, consult_text: str = ""):
        super().__init__()
        self.pending_consult = consult_text
        self.settings = QSettings("TazuneMado", "TazuneMado")
        self.history: list[dict] = []
        self.worker: llm.ChatWorker | None = None
        self.current: AssistantMessage | None = None
        self.stream_text = ""
        self.pending: list[str] = []
        self.active: backends.Found | None = None
        self.session_id = history.new_id()
        self.speaker: voice.SpeakWorker | None = None
        self.features: list = []
        self.features_label: QLabel | None = None
        self.news: dict | None = None
        self.news_box: QFrame | None = None
        self.finder: FindWorker | None = None
        self.search_done = False

        self.setWindowTitle(f"{APP_NAME}（TazuneMado） v{__version__}")
        self.resize(int(self.settings.value("w", 860)), int(self.settings.value("h", 760)))

        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 8, 10, 8)

        # 上の帯
        top = QHBoxLayout()
        top.addWidget(QLabel("AIモデル:"))
        self.model_box = QComboBox()
        self.model_box.setMinimumWidth(260)
        self.model_box.currentTextChanged.connect(lambda t: self.settings.setValue("model", t))
        top.addWidget(self.model_box, 1)
        b = QPushButton("再読み込み")
        b.setToolTip("LM Studioで読み込んだモデルの一覧を取り直します")
        b.clicked.connect(self.refresh_models)
        top.addWidget(b)
        b = QPushButton("新しい相談")
        b.clicked.connect(self.new_chat)
        top.addWidget(b)
        b = QPushButton("📖 コマンド辞典")
        b.setToolTip("コマンドの意味を調べます（AIがなくても使えます）")
        b.clicked.connect(lambda: self.open_dict())
        top.addWidget(b)
        self.health_btn = QPushButton("🩺 健康診断")
        self.health_btn.setToolTip("パソコンの状態をまとめて調べます（調べるだけで、何も変えません）")
        self.health_btn.clicked.connect(self.start_health)
        top.addWidget(self.health_btn)
        b = QPushButton("履歴")
        b.setToolTip("前の相談を見返します")
        b.clicked.connect(self.open_history)
        top.addWidget(b)
        b = QPushButton("設定")
        b.clicked.connect(self.open_settings)
        top.addWidget(b)
        root.addLayout(top)

        # 会話
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.chat = QWidget()
        self.chat.setObjectName("chat")
        self.chat_lay = QVBoxLayout(self.chat)
        self.chat_lay.setContentsMargins(4, 4, 4, 4)
        self.chat_lay.setSpacing(10)
        self.chat_lay.addStretch(1)
        self.scroll.setWidget(self.chat)
        root.addWidget(self.scroll, 1)
        self.scroll.verticalScrollBar().rangeChanged.connect(self._maybe_scroll)
        self._stick_bottom = True

        # 入力
        # 添付した画像の表示
        self.attach_box = QFrame()
        self.attach_box.setObjectName("cmdcard")
        ab = QHBoxLayout(self.attach_box)
        ab.setContentsMargins(8, 4, 8, 4)
        self.attach_pic = QLabel()
        ab.addWidget(self.attach_pic)
        ab.addWidget(QLabel("この画像もAIに見せます"), 1)
        rm = QPushButton("✕ 外す")
        rm.clicked.connect(self.clear_attachment)
        ab.addWidget(rm)
        self.attach_box.hide()
        root.addWidget(self.attach_box)
        self.attachment = ""

        bottom = QHBoxLayout()
        self.input = InputBox()
        self.input.setObjectName("input")
        self.input.setPlaceholderText("困っていることを書いてください（Enterで送信）。画面の写真は PrtScで撮って Ctrl+V で貼れます")
        self.input.setFixedHeight(72)
        self.input.submit.connect(self.send)
        self.input.image_given.connect(self.set_attachment)
        bottom.addWidget(self.input, 1)
        col = QVBoxLayout()
        self.send_btn = QPushButton("送信")
        self.send_btn.setObjectName("sendbtn")
        self.send_btn.clicked.connect(self.send)
        self.stop_btn = QPushButton("止める")
        self.stop_btn.clicked.connect(self.stop_ai)
        self.stop_btn.hide()
        self.img_btn = QPushButton("📎 画像")
        self.img_btn.setToolTip("エラー画面などの画像をAIに見せます")
        self.img_btn.clicked.connect(self.pick_image)
        col.addWidget(self.send_btn)
        col.addWidget(self.img_btn)
        col.addWidget(self.stop_btn)
        bottom.addLayout(col)
        root.addLayout(bottom)

        self.status = QLabel()
        self.status.setObjectName("status")
        root.addWidget(self.status)

        self.flush_timer = QTimer(self)
        self.flush_timer.setInterval(80)
        self.flush_timer.timeout.connect(self._flush)

        QShortcut(QKeySequence("Ctrl+N"), self, self.new_chat)

        self.show_welcome()
        QTimer.singleShot(100, self.refresh_models)
        # ほかの窓からの相談を待ち受ける（たずね窓がもう開いているとき用）
        self.receiver = consult.Receiver(self)
        self.receiver.received.connect(self.receive_consult)
        self.receiver.start()
        CommandCard.dict_opener = self.open_dict
        self.feature_worker = pcfeatures.FeatureWorker(self)
        self.feature_worker.done.connect(self.on_features)
        self.feature_worker.start()
        if self.settings.value("news_enabled", True, type=bool):
            self.news = news.load_cache()  # まず前回の分を出し、ネットの新しい分で置きかえる
            self._fill_news()
            self.news_worker = news.NewsWorker(self)
            self.news_worker.done.connect(self.on_news)
            self.news_worker.start()

    # ---- 画面まわり
    def _maybe_scroll(self, _min, maximum):
        if self._stick_bottom:
            self.scroll.verticalScrollBar().setValue(maximum)

    def add_widget(self, w: QWidget, align_right=False):
        wrap = QHBoxLayout()
        if align_right:
            wrap.addStretch(1)
            w.setMaximumWidth(int(self.width() * 0.75))
        wrap.addWidget(w, 0 if align_right else 1)
        holder = QWidget()
        holder.setLayout(wrap)
        wrap.setContentsMargins(0, 0, 0, 0)
        self.chat_lay.insertWidget(self.chat_lay.count() - 1, holder)
        self._stick_bottom = True
        return holder

    def clear_chat(self):
        while self.chat_lay.count() > 1:
            item = self.chat_lay.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()

    def show_welcome(self):
        box = QFrame()
        box.setObjectName("aibubble")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(20, 16, 20, 16)
        t = QLabel("🪟 たずね窓")
        t.setObjectName("welcometitle")
        lay.addWidget(t)
        d = QLabel("Ubuntuで困ったことを、日本語でたずねてください。\n"
                   "パソコンの中のAIが答えて、必要なコマンドはボタン1つで実行できます。\n"
                   "危ないコマンドは実行前に止めるので、安心して試せます。")
        d.setWordWrap(True)
        lay.addWidget(d)
        lay.addWidget(QLabel("よくある相談："))
        grid = QGridLayout()
        for i, q in enumerate(QUICK_QUESTIONS):
            b = QPushButton(q)
            b.setObjectName("chip")
            b.clicked.connect(lambda _=False, q=q: self.send(q))
            grid.addWidget(b, i // 2, i % 2)
        lay.addLayout(grid)
        self.features_label = QLabel()
        self.features_label.setObjectName("features")
        self.features_label.setWordWrap(True)
        self._fill_features()
        lay.addWidget(self.features_label)
        self.news_box = QFrame()
        self.news_box.setObjectName("newsbox")
        QVBoxLayout(self.news_box).setContentsMargins(10, 6, 10, 6)
        lay.addWidget(self.news_box)
        self._fill_news()
        hb = QPushButton("🩺 パソコンの健康診断をする（調べるだけで安全）")
        hb.setObjectName("chip")
        hb.clicked.connect(self.start_health)
        lay.addWidget(hb)
        self.setup_banner = QFrame()
        self.setup_banner.setObjectName("cmdcard")
        bl = QHBoxLayout(self.setup_banner)
        bt = QLabel("AIがまだ見つかりません。ボタンを押すと、Ubuntu公式のAIを入れて準備します。\n"
                    "（AIがなくても、上の「よくある相談」と健康診断は使えます）")
        bt.setWordWrap(True)
        bl.addWidget(bt, 1)
        bb = QPushButton("AIを準備する")
        bb.setObjectName("runbtn")
        bb.clicked.connect(self.open_setup)
        bl.addWidget(bb)
        self.setup_banner.setVisible(self.active is None and self.search_done)
        lay.addWidget(self.setup_banner)
        self.add_widget(box)

    def set_status(self, text: str):
        self.status.setText(text)

    # ---- AIの接続先
    def base_url(self) -> str:
        return self.active.url if self.active else backends.LMSTUDIO_URL

    def refresh_models(self):
        if self.finder is not None:
            return
        self.set_status("AIを探しています…")
        self.finder = FindWorker(self.settings.value("backend", backends.AUTO),
                                 self.settings.value("custom_url", ""), self)
        self.finder.found.connect(self.on_found)
        self.finder.start()

    def on_found(self, found):
        self.finder = None
        self.search_done = True
        self.active = found
        if hasattr(self, "setup_banner"):
            try:
                self.setup_banner.setVisible(found is None)
            except RuntimeError:  # 画面を作り直したあと
                pass
        if self.pending_consult:
            text, self.pending_consult = self.pending_consult, ""
            QTimer.singleShot(0, lambda: self.receive_consult(text))
        if found is None:
            self.model_box.clear()
            self.set_status("⚠ AIが見つかりません。「AIを準備する」を押すか、LM Studioのサーバーを起動してください。")
            return
        models = found.models
        saved = self.settings.value("model", "")
        self.model_box.blockSignals(True)
        self.model_box.clear()
        self.model_box.addItems(models)
        if saved in models:
            self.model_box.setCurrentText(saved)
        self.model_box.blockSignals(False)
        if models:
            self.settings.setValue("model", self.model_box.currentText())
            self.set_status(f"✔ {found.label}につながりました（モデル {len(models)} 個）")
        else:
            self.set_status(f"⚠ {found.label}につながりましたが、モデルが読み込まれていません。")

    def open_setup(self):
        dlg = SetupDialog(self)
        dlg.ready.connect(self.on_setup_ready)
        dlg.exec()

    def on_setup_ready(self, found):
        self.settings.setValue("backend", backends.AUTO)
        self.on_found(found)

    # ---- 会話
    def new_chat(self):
        if self.worker:
            self.stop_ai()
        self.history = []
        self.pending = []
        self.session_id = history.new_id()
        self.stop_speaking()
        self.clear_attachment()
        self.clear_chat()
        self.show_welcome()
        self.input.setFocus()

    def send(self, text: str | None = None):
        if self.worker:
            if isinstance(text, str) and text:
                self.pending.append(text)  # 答え終わってから送る
                self.set_status("AIが答え終わったら、実行結果を見せます")
            return
        image = ""
        if not isinstance(text, str) or not text:
            text = self.input.toPlainText().strip()
            image = self.attachment
            if not text and not image:
                return
            if not text:
                text = "この画面について教えてください。何が起きていて、どうすればいいですか？"
            self.input.clear()
        if self.active is None:
            r = None if (image or text.startswith("【")) else recipes.find(text)
            if r:
                if not self.history:
                    self.clear_chat()
                self.add_widget(UserBubble(text), align_right=True)
                self.history.append({"role": "user", "content": text})
                self.show_offline(recipes.answer(r))
                self.set_status("📘 AIが見つからないので、定番の答えを出しました（AIを準備すると、もっとくわしく答えます）")
                return
            self.input.setPlainText(text)
            if QMessageBox.question(self, APP_NAME, "AIがまだ見つかりません。\nいまAIを準備しますか？") == QMessageBox.Yes:
                self.open_setup()
            return
        if not self.history:
            self.clear_chat()
        self.add_widget(UserBubble(text, image), align_right=True)
        if not text.startswith("【"):
            hint = solved.find_similar(text)
            if hint:
                hm = AssistantMessage(self.settings)
                hm.send_result.connect(self.send)
                hm.speak_requested.connect(self.speak)
                self.add_widget(hm)
                hm.finalize(solved.hint_text(hint))
        entry = {"role": "user", "content": text}
        if image:
            entry["image"] = image
            self.clear_attachment()
        self.history.append(entry)
        self.ask_ai()

    # ---- 画像の添付
    def set_attachment(self, img: QImage):
        self.attachment = image_to_data_url(img)
        pm = QPixmap.fromImage(img).scaled(120, 60, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.attach_pic.setPixmap(pm)
        self.attach_box.show()
        self.input.setFocus()

    def clear_attachment(self):
        self.attachment = ""
        self.attach_box.hide()

    def pick_image(self):
        start = str(Path.home() / "ピクチャ")
        if not Path(start).exists():
            start = str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "AIに見せる画像を選ぶ", start,
                                              "画像 (*.png *.jpg *.jpeg *.webp *.bmp *.gif)")
        if path:
            img = QImage(path)
            if img.isNull():
                QMessageBox.warning(self, APP_NAME, "この画像は開けませんでした。")
            else:
                self.set_attachment(img)

    def ask_ai(self):
        include_pc = self.settings.value("include_pc", True, type=bool)
        zunda = self.settings.value("zunda_tone", False, type=bool)
        news_text = news.as_prompt(self.news) if self.settings.value("news_enabled", True, type=bool) else ""
        msgs = [{"role": "system", "content": build_system_prompt(include_pc, zunda, self.features, news_text)}]
        msgs += build_api_messages(self.history[-12:])
        model = self.model_box.currentText()
        no_think = self.settings.value("no_think", True, type=bool)
        unsupported = self.settings.value("no_think_unsupported", [], type=list) or []
        if no_think:
            # Qwen3などは「/no_think」で考える時間を省いてすぐ答える
            msgs[0]["content"] += "\n/no_think"
            add_to_last_text(msgs[-1], "\n/no_think")
        self.current = AssistantMessage(self.settings)
        self.current.send_result.connect(self.send)
        self.current.speak_requested.connect(self.speak)
        self.current.solved_clicked.connect(self.on_solved)
        self.current.question = self.last_question()
        self.stop_speaking()
        self.set_status("AIが考えています… 0秒")
        self.add_widget(self.current)
        self.stream_text = ""
        self._failed = ""
        self.worker = llm.ChatWorker(self.base_url(), model, msgs,
                                     no_think=no_think and model not in unsupported, parent=self)
        self.worker.no_think_unsupported.connect(lambda m=model: self._remember_unsupported(m))
        self.worker.chunk.connect(self._on_chunk)
        self.worker.thinking.connect(self.current.show_thinking)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_done)
        self.worker.start()
        self.started_at = time.monotonic()
        self.first_at = None
        self.saw_thinking = False
        self.worker.thinking.connect(lambda: setattr(self, "saw_thinking", True))
        self.flush_timer.start()
        self.send_btn.setEnabled(False)
        self.stop_btn.show()

    def _remember_unsupported(self, model: str):
        lst = self.settings.value("no_think_unsupported", [], type=list) or []
        if model not in lst:
            lst.append(model)
            self.settings.setValue("no_think_unsupported", lst)

    def _on_chunk(self, piece: str):
        self.stream_text += piece

    def _flush(self):
        if self.current and self.stream_text != self.current.full:
            self.current.set_live(self.stream_text)
        sec = int(time.monotonic() - self.started_at)
        visible = llm.visible_text(self.stream_text)[0]
        if visible and self.first_at is None:
            self.first_at = time.monotonic() - self.started_at
        if self.first_at is None:
            msg = f"AIが考えています… {sec}秒"
            if self.saw_thinking or "<think>" in self.stream_text:
                msg += "（考えるモデルです。遅いときは「設定」→「考えずにすぐ答える」）"
            elif sec >= 20 and not self.stream_text:
                msg += "（モデルが重いかもしれません。軽いモデルを試してください）"
        else:
            msg = f"AIが答えを書いています… {sec}秒（書き始めまで {self.first_at:.0f}秒）"
        self.set_status(msg)

    def _on_failed(self, msg: str):
        self._failed = msg

    def _on_done(self):
        self.flush_timer.stop()
        text = self.stream_text
        if self.current:
            self.current.finalize(text, self._failed)
        if text.strip():
            visible, _ = llm.visible_text(text)
            self.history.append({"role": "assistant", "content": visible or text})
            try:
                history.save(self.session_id, self.history)
            except OSError:
                pass
            if not self._failed and self.settings.value("auto_speak", False, type=bool):
                QTimer.singleShot(0, lambda t=visible or text: self.speak(t))
        elif self.history and self.history[-1]["role"] == "user":
            q = self.history[-1]["content"]
            r = None if (q.startswith("【") or self.history[-1].get("image")) else recipes.find(q)
            if r and self._failed:
                # AIにつながらなかったので、定番の答えで助ける
                QTimer.singleShot(0, lambda r=r: self.show_offline(recipes.answer(r)))
            else:
                # 失敗したときは、次にもう一度送れるよう質問を取り消す
                self.history.pop()
        self.worker = None
        self.current = None
        self.send_btn.setEnabled(True)
        self.stop_btn.hide()
        total = time.monotonic() - self.started_at
        if self._failed:
            self.set_status("⚠ うまく答えられませんでした")
        else:
            first = f"、書き始めまで {self.first_at:.0f}秒" if self.first_at is not None else ""
            self.set_status(f"✔ 答え終わりました（{total:.0f}秒{first}）")
        self.input.setFocus()
        if self.pending:
            QTimer.singleShot(0, lambda: self.send(self.pending.pop(0)))

    # ---- このPCの特徴
    def on_features(self, feats: list):
        self.features = feats
        self._fill_features()

    def _fill_features(self):
        lbl = self.features_label
        if lbl is None:
            return
        try:
            if not self.features:
                lbl.hide()
                return
            items = "<br>".join(f"・<b>{f.title}</b>：{f.detail}" for f in self.features)
            lbl.setText(f"🔎 <b>このパソコンの特徴</b>（AIにも伝えています）<br>{items}")
            lbl.show()
        except RuntimeError:  # 画面を作り直したあと
            self.features_label = None

    # ---- コマンド辞典
    def open_dict(self, entry: str = "", explain: str = ""):
        dlg = CommandDictDialog(self, entry=entry, explain=explain)
        dlg.try_command.connect(self.try_from_dict)
        dlg.ask_ai.connect(self.send)
        dlg.exec()

    def try_from_dict(self, cmd: str):
        if not self.history:
            self.clear_chat()
        msg = AssistantMessage(self.settings)
        msg.send_result.connect(self.send)
        self.add_widget(msg)
        msg.finalize("📖 **コマンド辞典から試すコマンド**\n\n「📖 意味」で中身を確かめてから、「▶ 実行」を押してください。\n"
                     f"```bash\n{cmd}\n```")

    # ---- ほかの窓からの相談
    def receive_consult(self, text: str):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if not self.search_done:  # AIを探している途中なら、見つかってから送る
            self.pending_consult = text
            self.set_status("📨 相談を受け取りました。AIの準備ができたら送ります…")
            return
        if self.active is None:
            self.input.setPlainText(text)
            self.set_status("📨 相談の内容を入力欄に入れました。AIが見つからないので、AIを準備してから送信してください")
            return
        if self.worker:
            self.send(text)  # 答えている途中なら、答え終わってから送る
            return
        if self.history:
            self.new_chat()  # 別の相談として始める
        self.send(text)
        self.set_status("📨 ほかの窓からの相談を受け取って、AIに送りました")

    # ---- ニュース
    def on_news(self, data):
        if data:
            self.news = data
        self._fill_news()

    def _fill_news(self):
        box = self.news_box
        if box is None:
            return
        try:
            lay = box.layout()
            while lay.count():
                item = lay.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            its = news.items(self.news) if self.settings.value("news_enabled", True, type=bool) else []
            if not its:
                box.hide()
                return
            lay.addWidget(QLabel(f"📰 <b>今週のLinuxニュース</b>（{self.news.get('updated', '')}）"))
            for it in its[:4]:
                b = QPushButton(f"【{it.get('category', '')}】{it['title']}")
                b.setObjectName("newsitem")
                b.clicked.connect(self.open_news)
                lay.addWidget(b)
            more = QPushButton(f"すべて見る（{len(its)}件）")
            more.clicked.connect(self.open_news)
            lay.addWidget(more, 0, Qt.AlignRight)
            box.show()
        except RuntimeError:  # 画面を作り直したあと
            self.news_box = None

    def open_news(self):
        if not news.items(self.news):
            return
        dlg = NewsDialog(self.news, self)
        dlg.ask.connect(self.send)
        dlg.exec()

    # ---- 解決した
    def last_question(self) -> str:
        for m in reversed(self.history):
            if m["role"] == "user" and not m["content"].startswith("【"):
                return m["content"]
        return ""

    def on_solved(self, question: str, answer: str):
        try:
            solved.add(question, answer)
            self.set_status("👍 記録しました。似た相談のときに、この手順を先に出します")
        except OSError:
            self.set_status("⚠ 記録できませんでした")

    # ---- AIなしの答え
    def show_offline(self, text: str):
        msg = AssistantMessage(self.settings)
        msg.send_result.connect(self.send)
        msg.speak_requested.connect(self.speak)
        msg.solved_clicked.connect(self.on_solved)
        msg.question = self.last_question()
        self.add_widget(msg)
        msg.finalize(text)
        self.history.append({"role": "assistant", "content": text})
        try:
            history.save(self.session_id, self.history)
        except OSError:
            pass

    # ---- 健康診断
    def start_health(self):
        if self.worker or getattr(self, "health_worker", None):
            return
        if not self.history:
            self.clear_chat()
        self.add_widget(UserBubble("🩺 パソコンの健康診断をお願いします"), align_right=True)
        self.set_status("🩺 パソコンの状態を調べています…（調べるだけで、何も変えません）")
        self.health_btn.setEnabled(False)
        self.health_worker = health.HealthWorker(self)
        self.health_worker.done.connect(self.on_health_done)
        self.health_worker.start()

    def on_health_done(self, res):
        self.health_worker = None
        self.health_btn.setEnabled(True)
        summary = "📋 **かんたん判定**（たずね窓が自動で判定しました）\n\n" + res.local_summary()
        msg = AssistantMessage(self.settings)
        msg.speak_requested.connect(self.speak)
        self.add_widget(msg)
        msg.finalize(summary)
        self.history.append({"role": "user", "content": "パソコンの健康診断をお願いします"})
        self.history.append({"role": "assistant", "content": summary})
        if self.active is None:
            self.set_status("🩺 健康診断が終わりました（AIを準備すると、エラーの中身までくわしく見てもらえます）")
            try:
                history.save(self.session_id, self.history)
            except OSError:
                pass
            return
        # くわしい読み解きはAIに頼む
        self.history.append({"role": "user", "content": health.AI_REQUEST + res.report()})
        self.ask_ai()

    # ---- 読み上げ
    def speak(self, text: str):
        self.stop_speaking()
        words = voice.speech_text(text)
        if not words:
            return
        label = self.settings.value("voice_label", voice.DEFAULT_SPEAKER)
        sid = int(self.settings.value("voice_id", 3))
        self.speaker = voice.SpeakWorker(words, sid, self)
        self.speaker.failed.connect(lambda m: self.set_status("⚠ " + m))
        self.speaker.started_speaking.connect(
            lambda: self.set_status(f"🔊 読み上げ中…（VOICEVOX:{voice.character_name(label)}）"))
        w = self.speaker
        self.speaker.finished.connect(lambda: self._speak_done(w))
        self.set_status("🔊 声を作っています…")
        self.speaker.start()

    def _speak_done(self, worker):
        if self.speaker is worker:  # 新しい読み上げを始めていたら触らない
            if self.status.text().startswith("🔊"):
                self.set_status("")
            self.speaker = None

    def stop_speaking(self):
        if self.speaker:
            self.speaker.stop()

    # ---- 履歴
    def open_history(self):
        dlg = HistoryDialog(self)
        dlg.open_session.connect(self.load_session)
        dlg.exec()

    def load_session(self, sid: str):
        try:
            data = history.load(sid)
        except (OSError, ValueError):
            QMessageBox.warning(self, APP_NAME, "この履歴は開けませんでした。")
            return
        if self.worker:
            self.stop_ai()
            self.worker.wait(2000)
        self.stop_speaking()
        self.pending = []
        self.clear_attachment()
        self.clear_chat()
        self.session_id = sid
        self.history = [{"role": m["role"], "content": m["content"]} for m in data.get("messages", [])]
        last_q = ""
        for m in data.get("messages", []):
            if m["role"] == "user" and not m["content"].startswith("【"):
                last_q = m["content"]
            if m["role"] == "user":
                shown = ("📷（このとき画面の画像も見せました）\n" + m["content"]) if m.get("had_image") else m["content"]
                self.add_widget(UserBubble(shown), align_right=True)
            else:
                msg = AssistantMessage(self.settings)
                msg.send_result.connect(self.send)
                msg.speak_requested.connect(self.speak)
                msg.solved_clicked.connect(self.on_solved)
                msg.question = last_q
                self.add_widget(msg)
                msg.finalize(m["content"])
        self.set_status(f"📂 履歴を開きました：{data.get('title', '')}（続けて相談できます）")

    def stop_ai(self):
        if self.worker:
            self.worker.stop()

    # ---- 設定
    def open_settings(self):
        if SettingsDialog(self.settings, self).exec():
            self.refresh_models()

    def closeEvent(self, e):
        self.settings.setValue("w", self.width())
        self.settings.setValue("h", self.height())
        if self.worker:
            self.worker.stop()
            self.worker.wait(2000)
        if self.speaker:
            self.speaker.stop()
            self.speaker.wait(2000)
        self.receiver.stop()
        super().closeEvent(e)


def find_icon() -> QIcon:
    for p in (Path(__file__).parent / "tazunemado.svg",
              Path("/usr/share/icons/hicolor/scalable/apps/tazunemado.svg")):
        if p.exists():
            return QIcon(str(p))
    return QIcon()


def main():
    path, rest = consult.parse_args(sys.argv[1:])
    text = consult.read_file(path) if path else ""
    if text and consult.send_to_running(text):
        sys.exit(0)  # 開いているたずね窓に渡せたので、こちらは終わる
    QGuiApplication.setDesktopFileName("tazunemado")
    app = QApplication([sys.argv[0]] + rest)
    app.setApplicationName("TazuneMado")
    app.setApplicationDisplayName(APP_NAME)
    app.setWindowIcon(find_icon())
    fams = set(QFontDatabase.families())
    for f in ("Noto Sans CJK JP", "Noto Sans JP", "IPAexGothic", "TakaoPGothic"):
        if f in fams:
            app.setFont(QFont(f, 11))
            break
    app.setStyleSheet(STYLE)
    w = MainWindow(consult_text=text)
    w.show()
    if path and not text:
        w.set_status(f"⚠ 相談のファイルを読めませんでした：{path}")
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
