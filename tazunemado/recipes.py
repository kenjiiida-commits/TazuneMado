"""AIが使えないときの「定番の答え」。

AIの答えと同じ書き方（```bash のブロック）にしてあるので、コマンドはボタンで実行できる。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Recipe:
    title: str
    keywords: tuple[str, ...]
    body: str


RECIPES: list[Recipe] = [
    Recipe("USBメモリが出てこない", ("usb", "ＵＳＢ", "メモリが", "外付け", "sdカード", "見えない", "出てこない", "認識"), """\
まず、パソコンがUSBメモリを見つけているかを調べます（調べるだけです）。
```bash
lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINTS
```
- 一覧に `sdb` などが出ていれば、パソコンは見つけています。「ファイル」アプリの左側に出ていないか見てください。
- 何も増えていなければ、別のUSBの差し込み口に差し直してみてください。

`FSTYPE` が `ntfs` や `exfat` なのに開けないときは、読み書きの部品を入れます。
```bash
sudo apt install -y ntfs-3g exfatprogs
```
元に戻す方法（部品を消す）：
```bash
sudo apt remove -y ntfs-3g exfatprogs
```"""),
    Recipe("音が出ない", ("音", "サウンド", "スピーカー", "イヤホン", "ヘッドホン", "聞こえ"), """\
まず画面で確かめます：右上のメニュー →「設定」→「サウンド」で、**出力装置** が使いたいスピーカーやイヤホンになっているか、音量が0でないかを見てください。

音の装置の一覧を調べます（調べるだけです）。
```bash
wpctl status
```
直らないときは、音の仕組み（PipeWire）を再起動します。設定は変わりません。
```bash
systemctl --user restart pipewire pipewire-pulse wireplumber
```"""),
    Recipe("Wi-Fiがつながらない・遅い", ("wi-fi", "wifi", "ワイファイ", "無線", "ネット", "インターネット", "つながらない", "繋がらない"), """\
Wi-Fiの状態を調べます（調べるだけです）。
```bash
nmcli radio wifi && nmcli device status
```
- 1行目が `disabled` なら、Wi-Fiが切れています。次で入れます。
```bash
nmcli radio wifi on
```
元に戻す方法（Wi-Fiを切る）：
```bash
nmcli radio wifi off
```
- 一覧に `wifi` の行がないときは、ドライバーが入っていないかもしれません。つなぎ窓 で調べられます。"""),
    Recipe("ディスクの空き容量を知りたい", ("空き容量", "容量", "ディスク", "ストレージ", "いっぱい", "残り"), """\
ディスクの使い方を調べます（調べるだけです）。`/` の行の `Avail` が空き容量です。
```bash
df -h -x tmpfs -x devtmpfs -x squashfs
```
ホームフォルダの中で、大きいフォルダを順に表示します（少し時間がかかります）。
```bash
du -sh ~/* ~/.cache 2>/dev/null | sort -h | tail -15
```
空きを増やすには、「ファイル」アプリの **ゴミ箱を空にする** のがいちばん安全です。"""),
    Recipe("Windowsの「タスクマネージャー」はどこ？", ("タスクマネージャー", "重い", "遅い", "固まる", "フリーズ", "メモリ使用"), """\
Ubuntuでは、アプリ一覧（画面左下のボタン）で **「システムモニター」** または **「リソース」** を探して開きます。どちらも、動いているソフトとCPU・メモリの使い方を見られます。

メモリをたくさん使っているソフトの上位を表示します（調べるだけです）。
```bash
ps -eo pid,comm,%mem,%cpu --sort=-%mem | head -15
```
固まったソフトは、システムモニターでそのソフトを右クリック →「終了」で止められます。"""),
    Recipe("Ubuntuを最新の状態にしたい", ("更新", "アップデート", "最新", "update", "upgrade"), """\
いちばんかんたんなのは、アプリ一覧の **「ソフトウェアの更新」** を開くことです。

コマンドでまとめて更新するときは、次の順に実行します。パスワードを聞かれます。
```bash
sudo apt update && sudo apt full-upgrade -y
```
```bash
sudo snap refresh
```
更新のあと「再起動してください」と出たら、作業を保存してから再起動してください。"""),
    Recipe("このパソコンの部品（CPU・メモリ）を知りたい", ("部品", "cpu", "スペック", "性能", "グラフィック", "gpu", "メモリは"), """\
CPUとメモリと画面の部品を表示します（調べるだけです）。
```bash
lscpu | grep -E 'Model name|^CPU\\(s\\)'; free -h | head -2; lspci | grep -iE 'vga|3d'
```
くわしく見たいときは くみ窓 が便利です。"""),
    Recipe("日本語入力ができない", ("日本語", "入力", "mozc", "半角", "全角", "ローマ字", "ibus"), """\
まず画面で設定します：右上のメニュー →「設定」→「キーボード」→「入力ソースを追加」→「日本語」→ **「日本語 (Mozc)」** を選びます。そのあと **半角/全角キー** で切り替えます。

一覧に Mozc がないときは、部品を入れます。
```bash
sudo apt install -y ibus-mozc
```
入れたら、一度ログアウトしてログインし直してください。

元に戻す方法：
```bash
sudo apt remove -y ibus-mozc
```
日本語入力の設定は もじ窓 でも案内しています。"""),
]


def find(text: str) -> Recipe | None:
    """質問に合う定番の答え。いちばん多くのことばが当てはまったものを選ぶ。"""
    t = text.lower()
    for r in RECIPES:
        if r.title in text:
            return r
    best, score = None, 0
    for r in RECIPES:
        s = sum(1 for k in r.keywords if k.lower() in t)
        if s > score:
            best, score = r, s
    return best


def answer(recipe: Recipe) -> str:
    return f"📘 **AIを使わない定番の答え：{recipe.title}**\n\n{recipe.body}"
