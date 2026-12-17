#!/usr/bin/env bash
# 卸载启动入口（不会删除便签数据）
set -u
rm -f "$HOME/.local/bin/sticky-notes" \
      "$HOME/.local/share/applications/sticky-notes.desktop" \
      "$HOME/.local/share/icons/hicolor/scalable/apps/sticky-notes.svg" \
      "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/sticky-notes.desktop"
echo "已卸载启动入口。便签数据仍保留在 ~/.local/share/sticky-notes/"
