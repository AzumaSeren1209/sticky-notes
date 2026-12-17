#!/usr/bin/env bash
# 安装到当前用户（无需 sudo）：命令行入口 + 应用菜单图标
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
ICONS="$HOME/.local/share/icons/hicolor/scalable/apps"
mkdir -p "$BIN" "$APPS" "$ICONS"

cat > "$BIN/sticky-notes" <<EOF
#!/bin/sh
exec /usr/bin/python3 "$DIR/run.py" "\$@"
EOF
chmod +x "$BIN/sticky-notes"
cp "$DIR/data/sticky-notes.svg" "$ICONS/sticky-notes.svg"

cat > "$APPS/sticky-notes.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=便签
Name[en]=Sticky Notes
Comment=桌面便签：随手记录，自动保存
Exec=$BIN/sticky-notes
Icon=sticky-notes
Terminal=false
Categories=Utility;
Keywords=note;sticky;memo;便签;笔记;
StartupWMClass=sticky-notes
Actions=new-note;manager;

[Desktop Action new-note]
Name=新建便签
Exec=$BIN/sticky-notes --new

[Desktop Action manager]
Name=便签管理器
Exec=$BIN/sticky-notes --manager
EOF

update-desktop-database "$APPS" >/dev/null 2>&1 || true
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
echo "已安装：在应用菜单搜索“便签”，或在终端运行 sticky-notes"
