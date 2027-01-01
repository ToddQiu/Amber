Amber Windows 本地版

双击 STock.exe 即可打开本地工作台，无需另外安装 Python 或 Node.js。
启动时会在本机启动专属服务，仅监听 127.0.0.1。关闭窗口后，程序会停止该服务。
本地持仓、流水和已保存的研究数据可在断网时使用。行情、新闻和第三方在线分析仍需网络。

数据位置
默认保存在 %APPDATA%\STock，其中 config.json 为个人配置，data 文件夹存放数据库。
如果已绑定本地工作区，配置与数据库在 %APPDATA%\STock\workspace.json 的 directory 所指目录中。
该路径不可用时，请检查磁盘与目录。请勿把含个人配置的文件夹发给他人。
首次安装不会自动从网站导入数据。安装包不包含个人持仓、账号、密钥或历史账本。

备份和更新
完整退出 Amber 后再备份配置与 data 文件夹。更换设备或恢复备份时请保留原始副本。
本地版不向 Amber 网站查询更新。更新前请核对发布的 SHA-256，再运行新版安装包。
启动失败时，可查看 %APPDATA%\STock 下的 desktop-service.log 和 desktop-launch.log。
