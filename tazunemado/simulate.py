"""実行する前に「試しに確かめる」。

本当に実行はせず、何が起きるかを確かめる方法があるコマンドだけ対応する。
  - apt の install / remove / purge / upgrade / full-upgrade / autoremove
        → apt-get -s（試し実行）で、入る部品・消える部品を数える
  - rm → 消えるもの（ファイル・フォルダ）とその大きさを一覧にする
"""
from __future__ import annotations

import re

_APT_RE = re.compile(r"^(?:sudo\s+(?:-\S+\s+)*)?(?:env\s+\S+=\S+\s+)*(apt-get|apt)\s+(.*)$")
_APT_ACTIONS = {"install", "remove", "purge", "upgrade", "full-upgrade", "dist-upgrade", "autoremove", "reinstall"}
_RM_RE = re.compile(r"^(?:sudo\s+(?:-\S+\s+)*)?rm\s+((?:-\S+\s+)*)(.+)$")
_UNSAFE = re.compile(r"\$\(|`|[;|&<>]")


def _segments(cmd: str) -> list[str]:
    return [s.strip() for s in re.split(r"&&|\|\||;|\n", cmd) if s.strip()]


def plan(cmd: str) -> str | None:
    """試し確認用のコマンドを作る。対応していなければ None。"""
    parts = []
    for seg in _segments(cmd):
        m = _APT_RE.match(seg)
        if m:
            args = [a for a in m.group(2).split() if a not in ("-y", "--yes", "-q", "-qq")]
            if args and args[0] in _APT_ACTIONS:
                if _UNSAFE.search(" ".join(args)):
                    return None
                parts.append("echo '### APT'; LANG=C apt-get -s " + " ".join(args) + " 2>&1")
            continue
        m = _RM_RE.match(seg)
        if m:
            targets = m.group(2).strip()
            if _UNSAFE.search(targets):
                return None
            parts.append(f"echo '### RM'; ls -ld -- {targets} 2>&1 | head -50; "
                         f"echo '### SIZE'; du -shc -- {targets} 2>/dev/null | tail -1")
    return "\n".join(parts) if parts else None


def summarize(output: str) -> str:
    """試し確認の結果を、やさしい日本語にまとめる。"""
    lines = []
    for block in re.split(r"^### ", output, flags=re.M):
        if block.startswith("APT"):
            inst = re.findall(r"^Inst (\S+)", block, flags=re.M)
            remv = re.findall(r"^Remv (\S+)", block, flags=re.M)
            new = [p for p in inst if not re.search(rf"^Inst {re.escape(p)} \[", block, flags=re.M)]
            upg = [p for p in inst if p not in new]
            if "E: " in block and not inst and not remv:
                err = re.search(r"^E: (.*)$", block, flags=re.M)
                lines.append("⚠ このままでは実行できないようです：" + (err.group(1) if err else ""))
                if "Unable to locate" in block:
                    lines.append("　→ 部品の一覧が古いのかもしれません。先に「sudo apt update」を実行すると見つかることがあります")
                continue
            if new:
                lines.append(f"📦 新しく入る部品：{len(new)}個（{'、'.join(new[:8])}{' ほか' if len(new) > 8 else ''}）")
            if upg:
                lines.append(f"⬆ 新しい版になる部品：{len(upg)}個")
            if remv:
                lines.append(f"🗑 消える部品：{len(remv)}個（{'、'.join(remv[:8])}{' ほか' if len(remv) > 8 else ''}）")
                important = [p for p in remv if re.match(r"(ubuntu-desktop|gnome-shell|gdm3|network-manager|linux-image)", p)]
                if important:
                    lines.append("❌ 大事な部品（" + "、".join(important) + "）も消えます。実行しないでください")
            if not (inst or remv):
                lines.append("✔ 変わる部品はありません（すでにその状態です）")
        elif block.startswith("RM"):
            body = [ln for ln in block.splitlines()[1:] if ln.strip()]
            missing = [ln for ln in body if "No such file" in ln]
            found = [ln for ln in body if ln not in missing]
            if found:
                lines.append(f"🗑 消えるもの：{len(found)}個")
                for ln in found[:6]:
                    kind = "フォルダ" if ln.startswith("d") else "ファイル"
                    lines.append(f"　・{kind}：{ln.split()[-1]}")
                if any(ln.startswith("d") for ln in found):
                    lines.append("⚠ フォルダは中身ごと消えます")
            if missing:
                lines.append(f"（見つからないもの：{len(missing)}個）")
        elif block.startswith("SIZE"):
            m = re.search(r"^(\S+)\s+total", block, flags=re.M)
            if m:
                lines.append(f"📏 合計の大きさ：{m.group(1)}")
    return "\n".join(lines) if lines else "確かめられることはありませんでした。"
