"""コマンド辞典を引く・コマンドを部品ごとに説明する。"""
from __future__ import annotations

import html
import re
import shlex
from dataclasses import dataclass

from .cmddict_data import CATEGORIES, ENTRIES, Entry

BY_NAME: dict[str, Entry] = {e.name: e for e in ENTRIES}
# 同じ意味の別名
ALIASES = {"killall": "pkill", "gunzip": "gzip", "unxz": "xz", "plocate": "locate", "netstat": "ss", "ifconfig": "ip",
           "nslookup": "dig", "traceroute": "tracepath", "vi": "less", "poweroff": "shutdown", "halt": "shutdown",
           "mkfs.ext4": "mkfs", "mkfs.exfat": "mkfs", "mkfs.vfat": "mkfs", "mkfs.fat": "mkfs", "mkfs.ntfs": "mkfs",
           "egrep": "grep", "zcat": "cat", "more": "less", "lsb-release": "lsb_release"}

LEVEL_TEXT = {"read": "🔍 調べるだけ", "change": "⚠ 変更する", "admin": "🔑 管理者が必要なことが多い",
              "danger": "⛔ 取り返しがつかないことがある"}
LEVEL_COLOR = {"read": "#2e7d32", "change": "#b8860b", "admin": "#e65100", "danger": "#c62828"}

# 記号の見分け方（長いものから順に）
_SYMBOLS = ["2>/dev/null", "&>/dev/null", "2>&1", "&&", "||", ">>", "|", ">", "<", ";", "&"]


def lookup(word: str) -> Entry | None:
    w = word.strip()
    if w in BY_NAME:
        return BY_NAME[w]
    base = w.rsplit("/", 1)[-1]
    base = ALIASES.get(base, base)
    return BY_NAME.get(base)


def search(query: str) -> list[Entry]:
    """名前・説明・検索用のことばから探す。名前が合うものを先に。"""
    q = query.strip().lower()
    if not q:
        return list(ENTRIES)
    exact, starts, other = [], [], []
    for e in ENTRIES:
        name = e.name.lower()
        hay = " ".join([e.short, e.desc, e.words, e.win, " ".join(e.subs), " ".join(e.opts)]).lower()
        if name == q or ALIASES.get(q) == e.name:
            exact.append(e)
        elif name.startswith(q):
            starts.append(e)
        elif q in hay or all(part in hay or part in name for part in q.split()):
            other.append(e)
    return exact + starts + other


# ------------------------------------------------------------ コマンドを部品に分ける
@dataclass
class Part:
    text: str        # 画面に出す部品
    meaning: str     # その意味
    kind: str        # command / sub / option / arg / symbol / unknown
    entry: Entry | None = None


def _split_symbols(cmd: str) -> list[str]:
    """記号の前後に空白を入れてから分ける（クォートの中は分けない）。"""
    out, buf, quote, i = [], "", "", 0
    while i < len(cmd):
        ch = cmd[i]
        if quote:
            buf += ch
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in "'\"":
            quote = ch
            buf += ch
            i += 1
            continue
        for sym in _SYMBOLS:
            if cmd.startswith(sym, i):
                if buf.strip():
                    out.append(buf)
                out.append(f"\x00{sym}")
                buf = ""
                i += len(sym)
                break
        else:
            buf += ch
            i += 1
    if buf.strip():
        out.append(buf)
    return out


def _opt_meaning(entry: Entry, tok: str) -> str | None:
    if tok in entry.opts:
        return entry.opts[tok]
    if "=" in tok:
        key = tok.split("=", 1)[0]
        for k, v in entry.opts.items():
            if k.rstrip("=") == key:
                return v
    # -i.bak のように、1文字のオプションのすぐ後ろに値が付いたもの
    if len(tok) > 2 and tok[0] == "-" and tok[1] != "-" and tok[:2] in entry.opts and not tok[2].isalpha():
        return f"{entry.opts[tok[:2]]}（{tok[2:]}）"
    # -30（head・tail の行数）
    m = re.fullmatch(r"-(\d+)", tok)
    if m and entry.name in ("head", "tail"):
        return f"{m.group(1)}行だけ表示（-n {m.group(1)} と同じ）"
    # -lh・-nnk・-iA3 のようにまとめて書いたもの
    if re.fullmatch(r"-[A-Za-z][A-Za-z0-9]+", tok):
        body, i, parts = tok[1:], 0, []
        while i < len(body):
            two = "-" + body[i:i + 2]
            if len(body) - i >= 2 and two in entry.opts and body[i + 1].isalpha():
                parts.append(f"{two}：{entry.opts[two]}")
                i += 2
                continue
            c = body[i]
            mm = entry.opts.get("-" + c)
            if not mm or not c.isalpha():
                return None
            num = re.match(r"\d+", body[i + 1:])
            if num:
                parts.append(f"-{c}{num.group(0)}：{mm}（{num.group(0)}）")
                i += 1 + len(num.group(0))
            else:
                parts.append(f"-{c}：{mm}")
                i += 1
        return "、".join(parts)
    return None


WRAPPERS = {"sudo", "env", "time", "nice", "nohup", "watch", "xargs"}  # 後ろにもう1つコマンドが来るもの
REDIRECTS = {">": "書き出す先のファイル", ">>": "書き足す先のファイル", "<": "読みこむファイル"}


def explain(cmdline: str) -> list[Part]:
    parts: list[Part] = []
    for line in [ln.strip() for ln in cmdline.strip().splitlines() if ln.strip() and not ln.strip().startswith("#")]:
        line = re.sub(r"^\$\s+", "", line)
        file_hint = ""
        for chunk in _split_symbols(line):
            if chunk.startswith("\x00"):
                sym = chunk[1:]
                e = BY_NAME.get(sym) or (BY_NAME["2>/dev/null"] if sym == "&>/dev/null" else None)
                parts.append(Part(sym, e.short if e else "記号", "symbol", e))
                file_hint = REDIRECTS.get(sym, "")
                continue
            try:
                toks = shlex.split(chunk)
            except ValueError:
                toks = chunk.split()
            if file_hint and toks:  # > のすぐ後ろはファイル名
                parts.append(Part(toks[0], file_hint, "arg"))
                toks = toks[1:]
                file_hint = ""
                if not toks:
                    continue
            entry: Entry | None = None
            wrapper: Entry | None = None
            expect_cmd = True
            for tok in toks:
                # すぐ前のオプションが値を取るなら、これはその値
                if parts and parts[-1].kind == "option" and _takes_value(parts[-1]) and len(tok) <= 40 \
                        and not (entry and tok in entry.opts and tok.startswith("-") and not re.fullmatch(r"[-+]?\d+\w*", tok)):
                    parts.append(Part(tok, f"すぐ前の {parts[-1].text} に渡す値", "arg"))
                    continue
                if expect_cmd:
                    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok):
                        parts.append(Part(tok, "このコマンドのあいだだけ使う設定（環境変数）", "arg"))
                        continue
                    if wrapper and tok.startswith("-"):
                        m = _opt_meaning(wrapper, tok)
                        parts.append(Part(tok, m or "オプション（この辞典にはのっていません）", "option", wrapper))
                        continue
                    if tok.startswith(("./", "../", "/")) and not lookup(tok):
                        parts.append(Part(tok, "この場所にあるプログラム（スクリプト）を実行する", "command", BY_NAME.get(".")))
                        expect_cmd = False
                        continue
                    e = lookup(tok)
                    if e:
                        parts.append(Part(tok, e.short, "command", e))
                        if e.name in WRAPPERS:
                            wrapper = e
                            continue  # 次の言葉もコマンド
                        entry = e
                        expect_cmd = False
                    else:
                        parts.append(Part(tok, "辞典にのっていないコマンドです", "unknown"))
                        expect_cmd = False
                    continue
                if entry is None:
                    parts.append(Part(tok, _arg_hint(tok), "arg"))
                    continue
                if tok in entry.subs:
                    parts.append(Part(tok, entry.subs[tok], "sub", entry))
                    continue
                if tok.startswith("-") or tok in entry.opts:
                    m = _opt_meaning(entry, tok)
                    if m:
                        parts.append(Part(tok, m, "option", entry))
                        continue
                    if tok == "--help":
                        parts.append(Part(tok, "使い方の説明を表示する", "option"))
                        continue
                    if tok.startswith("-"):
                        parts.append(Part(tok, "オプション（この辞典にはのっていません）", "option", entry))
                        continue
                parts.append(Part(tok, _arg_hint(tok), "arg"))
    return parts


_VALUE_OPTS = {"-type", "-size", "-mtime", "-name", "-iname", "-L", "-n", "-p", "-k", "-d", "-f", "-o", "-O", "-C", "-A", "-B",
               "-u", "-P", "-s", "-c", "-e", "-T", "-x", "--since", "--max-depth", "--sort"}


def _takes_value(p: Part) -> bool:
    """そのオプションが、後ろに値（-n 20 の 20 など）を取るか。"""
    opt = p.text
    if "=" in opt or not opt.startswith("-") or re.fullmatch(r"-[A-Za-z]{2,}\d*", opt) and not opt.startswith("--"):
        # --sort=... は値が中にある。-la のようなまとめ書きは値を取らないとみなす
        return opt in ("-type", "-size", "-name", "-mtime") or (opt.startswith("-") and len(opt) > 2 and opt[1] != "-" and opt in _VALUE_OPTS)
    if opt not in _VALUE_OPTS:
        return False
    # 意味の中に「-n 20」のような書き方があるか、値を取る決まったオプションなら値とみなす
    return bool(re.search(re.escape(opt) + r"\s\S", p.meaning)) or opt in ("-type", "-size", "-name", "-iname", "-mtime",
                                                                          "-o", "-O", "-C", "-d", "-f", "-u", "-P",
                                                                          "--since", "--max-depth")


def _arg_hint(tok: str) -> str:
    if tok.startswith("~"):
        return "ホームフォルダの中の場所"
    if tok.startswith("/dev/"):
        return "ディスクなどの装置"
    if tok.startswith(("/", "./", "../")):
        return "ファイルやフォルダの場所"
    if re.match(r"https?://", tok):
        return "インターネットのアドレス（URL）"
    if tok.endswith(".deb"):
        return "DEBファイル"
    if "*" in tok:
        return "当てはまるファイル全部（* は何文字でも）"
    if tok.startswith("$"):
        return "変数（中身に置きかわる）"
    return "コマンドに渡すもの（名前・ファイルなど）"


# ------------------------------------------------------------ 画面に出すHTML
def _e(s: str) -> str:
    return html.escape(s)


def _default_link(kind: str, value: str) -> str:
    return f"{kind}:{value}"


def explain_html(cmdline: str, link=_default_link) -> str:
    parts = explain(cmdline)
    if not parts:
        return "<p>コマンドが空です。</p>"
    rows = []
    for p in parts:
        color = {"command": "#1565c0", "sub": "#6a1b9a", "option": "#00695c", "symbol": "#ad1457",
                 "unknown": "#9e9e9e"}.get(p.kind, "#37474f")
        name = f"<a href='{_e(link('entry', p.entry.name))}'>{_e(p.text)}</a>" if p.entry and p.kind in ("command", "symbol") else _e(p.text)
        label = {"command": "コマンド", "sub": "やること", "option": "オプション", "symbol": "記号", "unknown": "コマンド",
                 "arg": "渡すもの"}[p.kind]
        rows.append(f"<tr><td style='padding:3px 10px 3px 0; white-space:nowrap'><code style='color:{color}; font-size:12pt'>"
                    f"<b>{name}</b></code></td><td style='color:#7b8794; padding-right:8px; white-space:nowrap'>{label}</td>"
                    f"<td>{_e(p.meaning)}</td></tr>")
    worst = _worst_level(parts)
    head = f"<p><span style='color:{LEVEL_COLOR[worst]}'><b>{LEVEL_TEXT[worst]}</b></span>"
    notes = [p.entry.note for p in parts if p.entry and p.entry.note and p.kind in ("command", "symbol")]
    unknown = [p.text for p in parts if p.kind == "unknown"]
    tail = ""
    if notes:
        tail += "".join(f"<p style='color:#8a5a00'>⚠ {_e(n)}</p>" for n in dict.fromkeys(notes))
    if unknown:
        tail += (f"<p style='color:#52606d'>「{_e('、'.join(unknown))}」は辞典にのっていません。"
                 "「AIにくわしく聞く」で調べられます。</p>")
    return head + "</p><table>" + "".join(rows) + "</table>" + tail


def _worst_level(parts: list[Part]) -> str:
    order = ["read", "change", "admin", "danger"]
    lv = "read"
    for p in parts:
        if p.entry and p.kind in ("command", "symbol"):
            if order.index(p.entry.level) > order.index(lv):
                lv = p.entry.level
    return lv


def entry_html(e: Entry, link=_default_link) -> str:
    h = [f"<h2 style='margin-bottom:2px'><code>{_e(e.name)}</code></h2>",
         f"<p style='font-size:13pt'><b>{_e(e.short)}</b></p>",
         f"<p><span style='color:{LEVEL_COLOR[e.level]}'>{LEVEL_TEXT[e.level]}</span>　<span style='color:#7b8794'>{_e(e.cat)}</span></p>",
         f"<p>{_e(e.desc)}</p>"]
    if e.win:
        h.append(f"<p>🪟 <b>Windowsでいうと：</b>{_e(e.win)}</p>")
    if e.pkg:
        h.append(f"<p>📦 最初は入っていないことがあります。入れるには <code>sudo apt install {_e(e.pkg)}</code>"
                 f"　<a href='try:sudo apt install -y {_e(e.pkg)}'>▶ 入れる</a></p>")
    if e.subs:
        h.append("<h3>やること（サブコマンド）</h3><table>")
        h += [f"<tr><td style='padding:2px 12px 2px 0'><code><b>{_e(k)}</b></code></td><td>{_e(v)}</td></tr>" for k, v in e.subs.items()]
        h.append("</table>")
    if e.opts:
        h.append("<h3>よく使うオプション</h3><table>")
        h += [f"<tr><td style='padding:2px 12px 2px 0'><code><b>{_e(k)}</b></code></td><td>{_e(v)}</td></tr>" for k, v in e.opts.items()]
        h.append("</table>")
    if e.ex:
        h.append("<h3>よく使う形</h3><table>")
        for cmd, meaning in e.ex:
            h.append(f"<tr><td style='padding:4px 12px 4px 0'><code style='background:#eef2f6'>{_e(cmd)}</code></td>"
                     f"<td>{_e(meaning)}</td><td style='white-space:nowrap'>"
                     f"<a href='{_e(link('try', cmd))}'>▶ 試す</a>　<a href='{_e(link('explain', cmd))}'>📖 部品ごとに</a></td></tr>")
        h.append("</table>")
    if e.note:
        h.append(f"<p style='color:#8a5a00'>⚠ <b>気をつけること：</b>{_e(e.note)}</p>")
    h.append(f"<p><a href='{_e(link('ask', e.name))}'>🤖 AIにくわしく聞く</a></p>")
    return "".join(h)


def categories() -> list[str]:
    return CATEGORIES
