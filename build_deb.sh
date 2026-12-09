#!/bin/bash
# たずね窓 DEBパッケージ作成スクリプト
set -e
cd "$(dirname "$0")"
VER=$(python3 -c "import re;print(re.search(r'\"(.+)\"',open('tazunemado/__init__.py').read()).group(1))")
PKG=tazunemado
OUT=build/${PKG}_${VER}_all
rm -rf build && mkdir -p "$OUT/DEBIAN" "$OUT/usr/share/$PKG" "$OUT/usr/bin" \
  "$OUT/usr/share/applications" "$OUT/usr/share/icons/hicolor/scalable/apps" "$OUT/usr/share/doc/$PKG"

cp -r tazunemado "$OUT/usr/share/$PKG/"
find "$OUT" -name '__pycache__' -prune -exec rm -rf {} +
cp tazunemado/tazunemado.svg "$OUT/usr/share/icons/hicolor/scalable/apps/"
cp LICENSE "$OUT/usr/share/doc/$PKG/copyright"

cat > "$OUT/usr/bin/$PKG" <<'SH'
#!/bin/sh
PYTHONPATH=/usr/share/tazunemado exec python3 -m tazunemado "$@"
SH
chmod 755 "$OUT/usr/bin/$PKG"

cat > "$OUT/usr/share/applications/$PKG.desktop" <<'DESK'
[Desktop Entry]
Type=Application
Name=TazuneMado
Name[ja]=たずね窓
GenericName=Ubuntu AI Helper
GenericName[ja]=Ubuntu相談役
Comment=Ask Ubuntu questions in Japanese to a local AI and run suggested commands safely
Comment[ja]=Ubuntuの困りごとをAIにたずねて、コマンドを安全に実行
Exec=tazunemado
Icon=tazunemado
Terminal=false
Categories=Utility;System;
Keywords=AI;help;LM Studio;terminal;command;相談;
StartupWMClass=TazuneMado
DESK

SIZE=$(du -sk "$OUT" | cut -f1)
cat > "$OUT/DEBIAN/control" <<CTL
Package: $PKG
Version: $VER
Section: utils
Priority: optional
Architecture: all
Installed-Size: $SIZE
Depends: python3 (>= 3.10), python3-pyside6.qtwidgets, python3-pyside6.qtgui, python3-pyside6.qtcore, pkexec | policykit-1
Maintainer: Kenji Iida <kenjiiida-commits@users.noreply.github.com>
Homepage: https://github.com/kenjiiida-commits/TazuneMado
Description: Ubuntu helper that answers in Japanese with a local AI
 TazuneMado (Tazune-mado) lets beginners coming from Windows ask
 Ubuntu questions in Japanese. A local AI answers, and suggested
 commands can be run with one button.
 The AI can be set up with one button using Canonical's official
 gemma4 inference snap, or LM Studio can be used instead.
 Screenshots of error messages can be pasted so the AI can read them.
 Answers can be read aloud with VOICEVOX, past conversations are saved,
 and related "Mado" series apps are suggested with a button to open them.
 A one-click health check, undo help for changed settings, and built-in
 answers for common problems (even without AI) are included.
 Settings panels can be opened with one button, PC-specific quirks are
 detected, solved cases are remembered locally, and apt or rm commands can
 be previewed before running.
 Weekly Linux news is shown on the start screen and given to the AI.
 A built-in command dictionary explains about 130 commands and shell
 symbols, and can break any command line into parts with plain explanations.
 Each command is checked before running: dangerous commands are blocked,
 and commands needing administrator rights ask for the password via pkexec.
 Conversations never leave the computer.
CTL
find "$OUT" -type d -exec chmod 755 {} +
find "$OUT/usr/share" -type f -exec chmod 644 {} +
dpkg-deb --root-owner-group --build "$OUT" "build/${PKG}_${VER}_all.deb"
echo "作成しました: build/${PKG}_${VER}_all.deb"
