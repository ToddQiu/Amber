# STock 历史归档目录（`legacy/`）

本目录集中存放已退居二线或暂停推进的历史支线与早期本地打包脚本，**不再作为日常云端工作台与 Windows 桌面壳的主线入口**。当前主线代码位于：

- 后端与 Web 工作台：`src/quant_news_monitor/`
- 云端桌面壳（Windows Electron）：`desktop/`
- 生产部署与运维脚本：`deploy/`
- 云端原生微信小程序候选：`miniprogram-cloud/`

## 归档内容

| 目录 | 原位置 | 说明 |
| --- | --- | --- |
| `legacy/miniprogram/` | `miniprogram/` | 早期公开来源直连版微信小程序（未登录直连），已被 `miniprogram-cloud/` 取代 |
| `legacy/pages/` | `pages/` | 早期 GitHub Pages 静态公开展示页面 |
| `legacy/desktop/` | `desktop/` | 旧本地/便携/私有桌面后端启动器与安装脚本（`portable-backend.cjs`、`server_entry.py`、`private-installer.nsi`、`restore-private-profile.cjs`、`PORTABLE_README.txt`） |
| `legacy/scripts/` | `scripts/` 与根目录 `.bat` | 旧私有安装包构建、直连小程序同步、GitHub Pages 生成、本地助手安装、一次性 QA 脚本及早期批处理入口 |
| `legacy/tests/` | `tests/` | 仅针对上述旧直连小程序、静态 Pages、便携/私有安装包的测试与验收脚本 |

> 本次归档保留了 `data/`、`dist/` 既有安装包、`项目资料/`、`交易/`、`miniprogram-cloud/` 以及云端模板 `desktop/default-config.json` 与 `desktop/THIRD_PARTY_NOTICES.txt`。
