"""パソコンの健康診断。調べるだけで、パソコンの状態は何も変えない。

結果は2つの形で使う：
  - report … AIに読ませる生の結果
  - local_summary … AIがなくても出せる、かんたんな判定（✅ ⚠ ❌）
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QThread, Signal


def _run(cmd: str, timeout: int = 20) -> str:
    env = dict(os.environ, LANG="C", LC_ALL="C", SYSTEMD_PAGER="", PAGER="cat")
    try:
        r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout, env=env)
        return (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return "（時間切れ）"
    except OSError as e:
        return f"（調べられませんでした：{e}）"


@dataclass
class Result:
    sections: list[tuple[str, str, str]] = field(default_factory=list)  # (項目, コマンド, 結果)
    judgments: list[tuple[str, str, str]] = field(default_factory=list)  # (印, 項目, ひとこと)

    def report(self) -> str:
        parts = []
        for name, cmd, out in self.sections:
            out = out if len(out) < 2500 else out[:800] + "\n…（省略）…\n" + out[-1500:]
            parts.append(f"### {name}\n$ {cmd}\n{out or '（表示なし）'}")
        return "\n\n".join(parts)

    def local_summary(self) -> str:
        lines = [f"- {mark} **{name}**：{msg}" for mark, name, msg in self.judgments]
        return "\n".join(lines)


CHECKS = [
    ("ディスクの空き", "df -h -x tmpfs -x devtmpfs -x squashfs -x overlay"),
    ("メモリ", "free -h"),
    ("起動してからの時間と負荷", "uptime"),
    ("更新できるソフト（apt）", "apt list --upgradable 2>/dev/null | tail -n +2"),
    ("更新できるソフト（snap）", "snap refresh --list 2>&1"),
    ("止まっているサービス", "systemctl --failed --no-legend --no-pager"),
    ("今回の起動で出た重大なエラー（最新30件）", "journalctl -b -p 3 -q --no-pager | tail -30"),
    ("温度", "sensors 2>/dev/null || cat /sys/class/thermal/thermal_zone*/temp 2>/dev/null"),
    ("バッテリー", "upower -i $(upower -e | grep -m1 BAT) 2>/dev/null | grep -E 'percentage|capacity|state'"),
]


def _judge(res: Result):
    get = {name: out for name, _, out in res.sections}
    j = res.judgments

    # ディスク
    worst = 0
    for line in get.get("ディスクの空き", "").splitlines()[1:]:
        m = re.search(r"(\d+)%\s+(\S+)$", line)
        if m and not m.group(2).startswith(("/boot/efi", "/snap")):
            worst = max(worst, int(m.group(1)))
    if worst >= 95:
        j.append(("❌", "ディスク", f"使用率 {worst}%。ほぼいっぱいです。ゴミ箱を空にするなど、すぐに空きを作りましょう"))
    elif worst >= 85:
        j.append(("⚠", "ディスク", f"使用率 {worst}%。そろそろ整理しましょう"))
    else:
        j.append(("✅", "ディスク", f"使用率 {worst}%。余裕があります"))

    # メモリ（スワップの使い方）
    m = re.search(r"Swap:\s+(\S+)\s+(\S+)", get.get("メモリ", ""))
    if m and m.group(2) not in ("0B", "0", "0Ki") and m.group(2).endswith("Gi") and float(m.group(2)[:-2]) >= 2:
        j.append(("⚠", "メモリ", f"スワップを {m.group(2)} 使っています。メモリが足りなくなっているかもしれません"))
    else:
        j.append(("✅", "メモリ", "足りています"))

    # 起動時間
    up = get.get("起動してからの時間と負荷", "")
    m = re.search(r"up\s+(\d+)\s+days?", up)
    if m and int(m.group(1)) >= 14:
        j.append(("⚠", "再起動", f"{m.group(1)}日間つけっぱなしです。更新を反映するため、ときどき再起動しましょう"))
    else:
        j.append(("✅", "再起動", "問題ありません"))

    # 更新
    n_apt = len([ln for ln in get.get("更新できるソフト（apt）", "").splitlines() if "/" in ln])
    snap = get.get("更新できるソフト（snap）", "")
    n_snap = 0 if ("All snaps up to date" in snap or not snap) else max(0, len(snap.splitlines()) - 1)
    total = n_apt + n_snap
    if total >= 50:
        j.append(("⚠", "更新", f"更新できるソフトが {total} 個あります。「ソフトウェアの更新」で更新しましょう"))
    elif total:
        j.append(("✅", "更新", f"更新できるソフトが {total} 個あります（急ぎではありません）"))
    else:
        j.append(("✅", "更新", "最新です"))

    # サービス
    failed = [ln for ln in get.get("止まっているサービス", "").splitlines() if ln.strip()]
    if failed:
        j.append(("⚠", "サービス", f"止まっているサービスが {len(failed)} 個あります"))
    else:
        j.append(("✅", "サービス", "止まっているものはありません"))

    # エラー
    errs = [ln for ln in get.get("今回の起動で出た重大なエラー（最新30件）", "").splitlines()
            if ln.strip() and "No journal files" not in ln and "-- No entries --" not in ln]
    if len(errs) >= 20:
        j.append(("⚠", "エラーの記録", f"重大なエラーが {len(errs)} 件以上あります。内容をAIに見てもらいましょう"))
    elif errs:
        j.append(("✅", "エラーの記録", f"{len(errs)} 件ありますが、多くは気にしなくてよいものです"))
    else:
        j.append(("✅", "エラーの記録", "ありません"))

    # 温度
    temps = []
    t = get.get("温度", "")
    temps += [float(x) for x in re.findall(r"\+(\d+(?:\.\d+)?)°C", t)]
    temps += [int(x) / 1000 for x in re.findall(r"^(\d{4,6})$", t, flags=re.M)]
    if temps:
        hot = max(temps)
        if hot >= 90:
            j.append(("❌", "温度", f"最高 {hot:.0f}℃。とても熱いです。通気口のほこりを確かめてください"))
        elif hot >= 80:
            j.append(("⚠", "温度", f"最高 {hot:.0f}℃。少し熱めです"))
        else:
            j.append(("✅", "温度", f"最高 {hot:.0f}℃。ふつうです"))

    # バッテリー
    m = re.search(r"capacity:\s+([\d.]+)%", get.get("バッテリー", ""))
    if m:
        cap = float(m.group(1))
        mark = "⚠" if cap < 60 else "✅"
        j.append((mark, "バッテリー", f"新品のときの {cap:.0f}% まで持ちます" + ("。交換を考える時期です" if cap < 60 else "")))


def run_checks() -> Result:
    res = Result()
    for name, cmd in CHECKS:
        if name == "温度" and not shutil.which("sensors") and not list(Path("/sys/class/thermal").glob("thermal_zone*")):
            continue
        if name == "バッテリー" and not shutil.which("upower"):
            continue
        if name.startswith("更新できるソフト（snap）") and not shutil.which("snap"):
            continue
        out = _run(cmd)
        if name == "バッテリー" and not out:
            continue
        res.sections.append((name, cmd, out))
    _judge(res)
    return res


class HealthWorker(QThread):
    done = Signal(object)  # Result

    def run(self):
        self.done.emit(run_checks())


AI_REQUEST = ("【健康診断】\nこのパソコンの健康診断の結果です。項目ごとに「✅ 問題なし」「⚠ 注意」「❌ すぐ対処」で1行ずつまとめ、"
              "注意や対処が必要なものだけ、次にすることを示してください。エラーの記録は、ふつうのパソコンでもよく出る"
              "気にしなくてよいものと、気にすべきものを分けてください。\n\n")
