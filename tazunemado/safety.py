"""コマンドの安全チェック。

AIが出したコマンドを、実行する前に「どれくらい気をつけるべきか」で分けます。
  BLOCK   … 取り返しがつかない操作。たずね窓からは実行しない
  ADMIN   … 管理者のパスワードが必要（sudo）
  CAUTION … ファイルを消す・設定を変えるなど、確認してから実行
  READ    … 調べるだけ（パソコンの状態を変えない）
  NORMAL  … その他
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass

BLOCK, ADMIN, CAUTION, READ, NORMAL = "block", "admin", "caution", "read", "normal"

LEVEL_LABEL = {
    BLOCK: "⛔ 危険なので実行できません",
    ADMIN: "🔑 管理者のパスワードが必要",
    CAUTION: "⚠ 変更をともなう操作",
    READ: "🔍 調べるだけ（安全）",
    NORMAL: "▶ ふつうのコマンド",
}

LEVEL_COLOR = {
    BLOCK: "#c62828",
    ADMIN: "#e65100",
    CAUTION: "#f9a825",
    READ: "#2e7d32",
    NORMAL: "#1565c0",
}

# 取り返しのつかない操作（理由つき）
_BLOCK_RULES: list[tuple[str, str]] = [
    (r"\brm\s+(-[a-zA-Z]*\s+)*(-[a-zA-Z]*[rR][a-zA-Z]*|--recursive)\b.*\s(/|/\*|~|~/|\$HOME|/home|/usr|/etc|/boot|/var|/bin|/lib|/sbin|/opt)/?\s*($|[;&|])",
     "大事なフォルダをまるごと消すコマンドです"),
    (r"--no-preserve-root", "システム全体を消すコマンドです"),
    (r"\bmkfs(\.\w+)?\b", "ディスクを初期化（中身を全消去）するコマンドです"),
    (r"\bwipefs\b", "ディスクの情報を消すコマンドです"),
    (r"\bdd\b.*\bof=/dev/", "ディスクに直接書き込むコマンドです"),
    (r">\s*/dev/(sd[a-z]|nvme\d|mmcblk\d|hd[a-z])", "ディスクに直接書き込むコマンドです"),
    (r"\bshred\b.*/dev/", "ディスクを消去するコマンドです"),
    (r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", "パソコンを固まらせるコマンドです"),
    (r"\bchmod\s+(-[a-zA-Z]*\s+)*-?R?\s*[0-7]*7[0-7]*\s+/\s*($|[;&|])", "システム全体の権限を壊すコマンドです"),
    (r"\bchmod\s+-R\b.*\s/(\s|$)", "システム全体の権限を壊すコマンドです"),
    (r"\bchown\s+-R\b.*\s/(\s|$)", "システム全体の持ち主を変えるコマンドです"),
    (r"\b(curl|wget)\b[^|;&]*\|\s*(sudo\s+)?(ba|z|da)?sh\b", "ネットから取ってきたものを確認せずに実行するコマンドです"),
    (r"\bapt(-get)?\s+(remove|purge|autoremove)\b.*\b(ubuntu-desktop|gnome-shell|gdm3|systemd|sudo|apt|dpkg|linux-image-generic|network-manager)\b",
     "Ubuntuが動かなくなるおそれのある削除です"),
    (r"\bpasswd\s+-d\b", "パスワードを消すコマンドです"),
    (r"\bmv\s+(/\*?|/usr|/etc|/bin|/boot)\s", "システムのフォルダを動かすコマンドです"),
]

# 変更をともなう操作
_CAUTION_WORDS = {
    "rm", "rmdir", "mv", "cp", "dd", "kill", "killall", "pkill", "reboot", "shutdown",
    "poweroff", "halt", "chmod", "chown", "ln", "truncate", "tee", "sed", "install",
    "update-grub", "grub-install", "modprobe", "rmmod", "ufw", "usermod", "useradd",
    "userdel", "groupadd", "passwd", "crontab", "mount", "umount", "fsck", "parted",
    "fdisk", "gdisk", "swapoff", "swapon", "flatpak", "snap", "dpkg", "apt", "apt-get",
    "pip", "pip3", "gsettings", "dconf", "nmcli", "systemctl", "timedatectl",
    "hostnamectl", "localectl", "update-alternatives", "git", "make",
}

# 「snap list」のように、変更なしで使えるサブコマンド
_READ_SUBCOMMANDS = {
    "apt": {"list", "show", "search", "policy", "depends", "rdepends"},
    "apt-cache": None,
    "snap": {"list", "info", "find", "version", "services", "connections"},
    "flatpak": {"list", "info", "search", "remotes"},
    "dpkg": {"-l", "-L", "-s", "--list", "--status", "--listfiles", "-S"},
    "systemctl": {"status", "list-units", "list-unit-files", "is-active", "is-enabled", "--failed"},
    "nmcli": {"device", "dev", "d", "connection", "con", "c", "general", "g", "radio", "r"},
    "gsettings": {"get", "list-keys", "list-schemas", "list-recursively", "range"},
    "git": {"status", "log", "diff", "show", "branch"},
    "pip": {"list", "show", "--version"},
    "pip3": {"list", "show", "--version"},
    "timedatectl": {"status", "show"},
    "hostnamectl": {"status"},
    "localectl": {"status"},
    "ufw": {"status"},
    "mount": None,  # 引数なしの mount は一覧表示
    "sed": None,  # -i が無ければ表示だけ（下で個別判定）
    "tee": None,
}

_READ_WORDS = {
    "ls", "cat", "head", "tail", "grep", "egrep", "find", "locate", "which", "whereis",
    "type", "file", "stat", "du", "df", "free", "uname", "lsb_release", "hostname",
    "whoami", "id", "groups", "date", "uptime", "lsblk", "blkid", "lsusb", "lspci",
    "lscpu", "lsmod", "lshw", "inxi", "hwinfo", "dmidecode", "sensors", "ip", "ifconfig",
    "iwconfig", "iw", "ping", "traceroute", "tracepath", "dig", "nslookup", "host",
    "ss", "netstat", "ps", "pgrep", "journalctl", "dmesg", "echo", "printf", "env",
    "printenv", "pwd", "wc", "sort", "uniq", "cut", "awk", "tr", "xdg-mime", "xrandr",
    "wpctl", "pactl", "aplay", "arecord", "glxinfo", "vulkaninfo", "nvidia-smi",
    "inxi", "fc-list", "locale", "rfkill", "upower", "acpi", "smartctl", "lsof",
    "apt-cache", "apt-mark", "ubuntu-drivers", "fwupdmgr", "loginctl", "md5sum",
    "sha256sum", "basename", "dirname", "realpath", "readlink", "test", "true",
    "column", "less", "tree", "lsattr", "getent", "nproc", "arch", "last", "w", "who",
}

# 画面を占有するので、たずね窓の中では動かせないコマンド
INTERACTIVE_WORDS = {
    "nano", "vi", "vim", "nvim", "emacs", "top", "htop", "btop", "less", "more",
    "man", "watch", "ssh", "mc", "alsamixer", "nmtui", "visudo", "vipw", "ranger",
    "python", "python3", "bash", "sh", "zsh", "su", "ftp", "telnet", "nmon", "iotop",
}

# 終わらないことがあるもの（止めるボタンで止める）
LONG_RUNNING_HINT = {"ping", "tail -f", "journalctl -f", "dmesg -w", "yes"}


@dataclass
class Verdict:
    level: str
    reason: str
    needs_root: bool
    interactive: bool
    note: str = ""

    @property
    def label(self) -> str:
        return LEVEL_LABEL[self.level]

    @property
    def color(self) -> str:
        return LEVEL_COLOR[self.level]


_SPLIT_RE = re.compile(r"&&|\|\||[;|\n&]")
_SUDO_RE = re.compile(r"(^|[;&|\n(]\s*|\s)sudo((\s+-[A-Za-z]+)*)\s+")


def _segments(cmd: str) -> list[list[str]]:
    """コマンドを「;」「&&」「|」などで区切って、単語のリストにする。"""
    out = []
    for part in _SPLIT_RE.split(cmd):
        part = part.strip()
        if not part or part.startswith("#"):
            continue
        try:
            words = shlex.split(part, comments=True)
        except ValueError:
            words = part.split()
        # 先頭の「VAR=値」や sudo、env、time などを読み飛ばす
        while words:
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
                words = words[1:]
            elif words[0] in {"sudo", "env", "time", "nice", "nohup", "command"}:
                words = words[1:]
                while words and words[0].startswith("-"):  # sudo -E などのオプション
                    words = words[1:]
            else:
                break
        if words:
            out.append(words)
    return out


def _word_is_read(words: list[str]) -> bool:
    w0 = words[0].rsplit("/", 1)[-1]
    if w0 == "sed":
        return not any(a.startswith("-i") or a == "--in-place" for a in words[1:])
    if w0 == "tee":
        return False
    if w0 == "mount":
        return len(words) == 1
    if w0 == "nmcli":
        change = {"up", "down", "add", "modify", "mod", "delete", "del", "connect",
                  "disconnect", "on", "off", "reload", "set", "edit", "import"}
        return not any(a in change for a in words[1:])
    if w0 in _READ_SUBCOMMANDS:
        allowed = _READ_SUBCOMMANDS[w0]
        if allowed is None:
            return True
        subs = [a for a in words[1:] if not a.startswith("--") or a in allowed]
        return bool(subs) and subs[0] in allowed
    return w0 in _READ_WORDS


def check(cmd: str) -> Verdict:
    text = cmd.strip()
    if not text:
        return Verdict(BLOCK, "コマンドが空です", False, False)

    for pattern, reason in _BLOCK_RULES:
        if re.search(pattern, text):
            return Verdict(BLOCK, reason, False, False,
                           "どうしても必要なときは、意味をよく調べてから自分で端末に入力してください。")

    needs_root = bool(_SUDO_RE.search(" " + text)) or text.startswith("pkexec ")
    segs = _segments(text)
    first_words = [s[0].rsplit("/", 1)[-1] for s in segs]

    shells = {"python", "python3", "bash", "sh", "zsh"}
    # 「python3 -c ...」「bash script.sh」のように引数があれば対話式ではない
    interactive = any(
        s[0].rsplit("/", 1)[-1] in INTERACTIVE_WORDS
        and not (s[0].rsplit("/", 1)[-1] in shells and len(s) > 1)
        for s in segs
    )

    note = ""
    if any(h in text for h in LONG_RUNNING_HINT) and not re.search(r"\bping\b.*\s-c\s*\d", text):
        if re.search(r"\bping\b|tail -f|journalctl -f|dmesg -w|\byes\b", text):
            note = "終わらないコマンドです。結果が見えたら「止める」を押してください。"

    has_redirect = bool(re.search(r"(^|[^2&])>{1,2}\s*[^&\s]", text))
    all_read = bool(segs) and all(_word_is_read(s) for s in segs) and not has_redirect

    if needs_root:
        return Verdict(ADMIN, "管理者の権限で実行します", True, interactive, note)
    if all_read:
        return Verdict(READ, "パソコンの状態を調べるだけです", False, interactive, note)
    if has_redirect or any(w in _CAUTION_WORDS for w in first_words):
        return Verdict(CAUTION, "ファイルや設定が変わる可能性があります", False, interactive, note)
    return Verdict(NORMAL, "", False, interactive, note)


def strip_sudo(cmd: str) -> str:
    """pkexec でまとめて管理者実行するので、中の sudo を外す。"""
    return _SUDO_RE.sub(lambda m: m.group(1), " " + cmd).strip()
