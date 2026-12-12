# STock 业务约定

只保留当前有效的决策。规则变更时同步修改对应条目和实现链接，旧版本可从 Git 查阅。

## 账号与数据归属

- 登录后直达对应工作台，从「我的账号」进入管理。账号用于认证，工作空间决定业务数据归属。服务端用所属空间和组合 ID 共同定位并校验权限，同名组合也要区分。[账号与授权](src/quant_news_monitor/hosted.py)
- MH 成员共同编辑获授权的原账本。普通个人账号之间隔离。管理员可跨空间编辑原账本，无需复制。模型密钥按账号独立配置。[共享账本](src/quant_news_monitor/hosted_portfolio.py) · [账号设置](src/quant_news_monitor/hosted_accounts.py)
- 网页版和桌面版共用云端业务数据。设备偏好和未提交表单留在本机。工作台生成研究信号，不连接券商或自动下单。[产品说明](README.md)

## 持仓与估值

- 待建仓标的可参与研究，实际建仓前不计入持仓市值。建仓、加仓、减仓和清仓写入对应组合的「方案流水」。存量导入单列为「期初持仓导入」，不虚构成交日期、费用或现金流。[待建仓](src/quant_news_monitor/ui/portfolio_pending.js) · [流水](src/quant_news_monitor/portfolio_trades.py)
- 持仓和待建仓优先显示完整手填区间。自动估值采用同源价格除以 PE‑TTM 得到隐含每股盈利，再乘同市场、同行业盈利普通股 PE‑TTM 的第 25 和 75 百分位。样本排除本股。[估值计算](src/quant_news_monitor/portfolio_valuation.py)
- 同行不足 3 家或分位数重合时，明确标注本股倍数 ±20% 的敏感性情景。基金、逆回购和每股盈利非正的标的不套用公司 PE‑TTM。缺数、币种不符或报价过期时保留原因。[估值展示](src/quant_news_monitor/ui/portfolio_workspace.js)

## 情绪与报告

- 顶部情绪试用原评分 80% 加 CNN 总分 20%，七个分项只作解释。CNN 缺失、时间无效或超过 4 天时沿用原评分。原评分缺失时不能单用 CNN 补分。试用权重尚未验证预测效果。[合成规则](src/quant_news_monitor/mood_cnn.py)
- 早晚报在请求时锁定顶部评分、CNN 指数和各自数据时间，统一显示北京时间。后续 PDF 导出沿用本期快照。[报告快照](src/quant_news_monitor/briefing_sentiment.py)

## 两端发布

- 共用功能部署至同一云端服务，网页和桌面分别验证。桌面壳、预加载、原生导出或安装流程变更时，同步构建、验证并发布安装包，更新下载入口与说明。桌面更新包校验 SHA‑256 后走交互安装。[发布规则](AGENTS.md) · [更新器](desktop/updater.cjs)
