# STock 跨会话协作

- 新会话先读 [PROJECT_STATE.md](PROJECT_STATE.md) 和 [TODO.md](TODO.md)，再看 `git status -sb`、`git log -5 --oneline`。按照任务查阅 [DECISIONS.md](DECISIONS.md) 和 [CHANGELOG.md](CHANGELOG.md) 相关段落。有争议时回查对应会话、实现或用户最新确认。
- 改动前核对本地未提交内容和 GitHub 主线。可用 `git fetch origin` 后比较 `git rev-list --left-right --count HEAD...origin/main`。本机没有凭据时用已授权的 GitHub 连接器核对主线提交。无法联网时注明核对范围。保留其他会话和其他设备的变更，禁止盲目覆盖或强推。
- 交接时把当前状态和验证边界写进 PROJECT_STATE，变化的业务约定写进 DECISIONS，重要改动按日期追加到 CHANGELOG，未完成项及验收条件写进 TODO。只更新有变化的部分，已完成项从 TODO 移除。交接文件不存放密码、令牌、个人账号、持仓明细或生产机密。
- 多个会话同时开发时按任务分支或工作树隔离，提交前重新核对差异。发布和同步以实际授权为准，分别记录本地、GitHub、生产服务和安装包的结果。

## STock release requirements

- 网页版与桌面版必须同步更新；网站和云端数据库为唯一业务数据来源，保留现有账号、MH 共用和个人隔离权限。
- 共用界面、接口和业务逻辑的更新部署到同一云端服务，并分别验证网页端与桌面壳中的相关操作。
- 涉及 Electron 壳、预加载脚本、原生导出或桌面安装流程的更新，需要同步构建、验证和发布新的桌面安装包，并更新网站下载入口及版本说明。
- 完成说明区分云端共用更新与需要重新安装的客户端更新。不得只更新一端却声称两端都已更新，也不得把尚未实现的客户端自动升级说成已完成。
- 浏览器与隐藏 Electron 验证遵循用户的后台、不抢焦点偏好及本次授权范围。
