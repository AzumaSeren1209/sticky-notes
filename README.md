# 便签 · Sticky Notes

Python + GTK3 桌面便签

[下载发布包](https://github.com/AzumaSeren1209/sticky-notes/releases/latest)

- Windows 10/11 x64 解压整个 ZIP 后双击 StickyNotes.cmd。数据保存在 %LOCALAPPDATA%\sticky-notes。移动程序前请先取消开机启动。Windows 版为实验版，托盘和单实例行为可能与 Linux 不同。
- Ubuntu 24.04 可使用 sudo apt install ./sticky-notes_1.0.0_all.deb 安装。下文的脚本安装、桌面集成和路径说明适用于 Linux 源码版。

## 启动

```bash
./install.sh          # 安装到应用菜单（仅当前用户，无需 sudo）
sticky-notes          # 或在应用菜单中搜索“便签”
python3 run.py        # 不安装也可以直接运行
```

| 参数 | 作用 |
|---|---|
| `--new` | 新建一张便签 |
| `--manager` | 打开便签管理器 |
| `--autostart` | 只恢复上次显示的便签（开机启动时使用） |

程序是单实例的：已在运行时再次启动，会打开**便签管理器**，方便找回隐藏的便签。

## 使用

- **拖动**：按住便签顶部标题栏或边缘空白处
- **调整大小**：拖动四边或右下角 ◢
- **＋**：新建便签　**📌**：置顶　**⋯**：颜色 / 删除 / 管理器 / 退出　**✕**：隐藏
- 右键标题栏也能打开菜单
- **文字格式**：光标框选便签文字后会弹出浮动选框，支持 **加粗** 与 **划去**（自动保存，支持撤销/重做）
- 快捷键：`Ctrl+N` 新建，`Ctrl+W` 隐藏，`Ctrl+B` 加粗，`Ctrl+Shift+X` 划去，`Ctrl+Z` 撤销，`Ctrl+Shift+Z` / `Ctrl+Y` 重做
- **隐藏 ≠ 删除**：隐藏的便签在管理器里点“显示”即可找回
- **删除**：有内容的便签进入废纸篓，可恢复；空白便签直接删除
- 管理器里可勾选**开机启动**

## 数据与备份

```
~/.local/share/sticky-notes/
├── notes.json            # 全部便签（内容、颜色、位置、大小、置顶、隐藏状态）
├── notes.json.bak        # 上一次保存的版本
└── backups/notes-日期.json  # 每日快照，保留最近 7 天
```

- 停止输入 0.4 秒后自动保存，写入采用“临时文件 + 原子替换”，避免断电损坏
- 数据文件损坏时会自动从 `.bak` 恢复，并保留损坏文件副本
- 备份/迁移：复制整个 `~/.local/share/sticky-notes/` 目录即可
- 可用环境变量 `STICKY_NOTES_DATA` 指定其他数据目录

## 可选：托盘图标

GNOME 默认没有托盘入口。如需托盘图标，安装以下包后重启程序即可（程序会自动检测）：

```bash
sudo apt install gir1.2-ayatanaappindicator3-0.1
```

## 卸载

```bash
./uninstall.sh   # 移除启动入口和开机启动，保留便签数据
```

## 测试

```bash
python3 -m unittest tests/test_store.py -v
```
