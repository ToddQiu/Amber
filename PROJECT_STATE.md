# STock 当前状态

最近核对于 2026-12-14（北京时间）。接手时先看 [待办](TODO.md)，再按任务查 [业务约定](DECISIONS.md) 和 [更新记录](CHANGELOG.md)。如有新提交或新发布，以最新核验结果更新本页。

## 从哪里继续

| 工作方向 | 入口 | 当前约定 |
| --- | --- | --- |
| 主线与持仓 | [服务入口](src/quant_news_monitor/hosted.py) · [持仓](src/quant_news_monitor/hosted_portfolio.py) · [界面](src/quant_news_monitor/ui/) | 网站和云端数据库为业务主源。账号、空间和组合分开校验 |
| 行情与数据 | [共享行情服务](src/quant_news_monitor/shared_services.py) · [资产报价](src/quant_news_monitor/asset_quotes.py) | 复用公共行情，用户账本按空间隔离 |
| 研究与估值 | [研究缓存](src/quant_news_monitor/research_ledger.py) · [PE‑TTM](src/quant_news_monitor/portfolio_valuation.py) | 查发布日期、指标口径和证据覆盖，保留缺失原因 |
| 运维与桌面 | [部署](deploy/README.md) · [桌面壳](desktop/main.cjs) · [安装包](scripts/build_desktop_package.py) | 桌面壳加载云端工作台，更新包校验后交互安装 |
| 小程序 | [云端候选](miniprogram-cloud/README.md) · [历史分支](legacy/README.md) | 新开发从云端候选开始，旧直连版已归档 |

## 版本与核对方法

- 12 月 14 日云端「每日盈亏」已接入组合独立的历史结算数据。仅使用所属工作空间的私有文件，不经交易记录接口。已比对导入前后账本和交易记录，核验线上年度结果、模拟隔离，以及通过隔离环境加载线上响应的网页模式和隐藏桌面 1.2.0。未更换安装包。
- 12 月 14 日已在云端「组合分析」上线[每日盈亏](src/quant_news_monitor/portfolio_daily.py)。个人与共享组合的只读接口已核验，网页版和隐藏的 1.2.0 桌面端均通过线上日历、明细、周期、图表、金额与收益率、模拟切换检查。用本机系统代理访问正常，未改持仓或更换安装包。云端保留已有的行业分布与导航差异，按功能核验，未做整站替换。

- 12 月 14 日已发布 `9dcc5da` 的持仓工具栏共用样式。公网返回的 CSS 与提交一致，健康检查正常。16 项界面测试已通过。用线上工具栏、脚本和样式在隔离环境分别验证无桌面桥接的网页模式与隐藏的 1.2.0 桌面壳，覆盖同排、窄窗换行和五个页签切换。未在真实账号中操作持仓。

- 私有仓库为 [ToddQiu/STock](https://github.com/ToddQiu/STock)，主分支为 `main`。用 Git 和远端实际提交判断是否同步。旧的按日期命名的交接稿仅供追溯。
- 本地 [桌面版本](desktop/package.json) 与网站 [桌面发布接口](https://stockfortodd.kdns.fr/api/desktop/release) 已核对为 **1.2.0**。接口只证明在发安装包的版本。云端服务是否运行某次提交需单独核实。
- 12 月 1 日的部署记录包括共享行情服务、研究缓存修复及桌面 1.2.0。12 月 12 日整理版本和交接资料，未重新部署业务或替换网站安装包。
- 共享功能和客户端分别按 [发布规则](AGENTS.md) 验证。项目内未跟踪的本地运维记录、凭据、数据库、私人导入和历史截图不进入源码同步。
