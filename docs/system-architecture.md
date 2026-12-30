# STock 系统结构与数据流

2026-12-30 修订。按本地源码绘制，涵盖桌面版、独立命令行、网站、小程序候选和可选网关。图中的运行入口表示源码能力，不代表这些服务已经部署。

[放大查看结构图](system-architecture.svg) · [项目状态](../PROJECT_STATE.md) · [业务约定](../DECISIONS.md)

![STock 系统结构与数据流](system-architecture.svg)

## 运行边界

```mermaid
flowchart TB
  subgraph L["桌面版 · 本机工作区"]
    Start["start_desktop_app.ps1 或安装版"] --> Shell["Electron · main.cjs"]
    Shell --> Boot["portable-backend.cjs → server_entry.py"]
    Boot --> Local["DashboardServer · 127.0.0.1"]
    Shell -->|工作台请求| Local
    Local --> DH["DashboardHandler"]
    DH --> LA["AppState · 本机实例"]
    LA --> LocalDisk[("本机配置、账本、数据库与报告")]
    LA --> Device["本机提醒与本地助手"]
  end
  subgraph H["网站 · 独立进程与工作区"]
    Browser["网页 · Cookie"] --> Web["HostedServer / HostedHandler"]
    Mini["小程序候选 · 独立令牌"] -->|HTTPS| Web
    Web --> Auth["HostedAccounts · 账号、群组与授权"]
    Auth --> Accounts[("accounts.sqlite3")]
    Auth -->|成员身份| Scope{"选择当前工作区"}
    Scope -->|管理端| Root["管理员根工作区"]
    Scope -->|共享组| MH["MH · groups/组 ID"]
    Scope -->|个人| Personal["members/成员 ID"]
    Root & MH & Personal --> HA["各自的 HostedState"]
    HA --> Private[("对应工作区的配置与数据库")]
    HA -->|额外组合授权| Shared["SharedPortfolioState"]
    Shared --> Owner[("所有者的指定组合")]
    HA --> Pool["SharedMarketPool · 公共行情、财报日历及翻译"]
    HA --> Sent["网站公用日频情绪"]
  end
  LA -. 复用实现 .-> Core["工作台业务模块 · 下图"]
  HA -. 复用实现 .-> Core
  CLI["news-monitor-ui · 独立启动"] --> Local
  CLI2["news-monitor · 命令行"] --> Monitor["NewsMonitor 与 NewsStore"]
  LegacyMini["可选私有只读网关"] -->|回环请求| Local
  Public["可选公开只读网关"] --> JSON[("脱敏 JSON 快照")]
```

- **桌面**通过 [启动器](../desktop/portable-backend.cjs) 选择工作区和后端，源码模式使用 Python，安装版可启动打包的服务。[后端入口](../desktop/server_entry.py) 仅绑定本机回环地址，优先复用上次端口，端口冲突时由系统分配。父进程断开后关闭服务。独立的 `news-monitor-ui` 默认端口为 8765，桌面客户端不依赖这个固定端口。
- **网站**用 [账号库](../src/quant_news_monitor/hosted_accounts.py) 校验成员状态和归属。管理员可按权限进入目标工作区。MH 共享同一份组数据，普通成员使用个人工作区。[共享组合视图](../src/quant_news_monitor/hosted_portfolio.py) 只读写授予的组合。禁用、转组和删组时回收对应的内存实例及订阅，保留磁盘档案。工作区切换不会迁移用户账本。
- **公共数据**由 [网站服务池](../src/quant_news_monitor/shared_services.py) 复用跨资产、ADR、韩股、指数、财报日历和翻译服务，工作区保留各自的配置与关注范围。可选的 [公共研究库](../src/quant_news_monitor/shared_layer.py) 是另一条只读路径，默认关闭。启用时只对允许的公共资料类型提供缺项回退。
- **其他入口**中，[小程序候选](../miniprogram-cloud/README.md) 通过网站 `/api/mini/session` 及业务接口访问服务。`mini_gateway` 与 `public_gateway` 是独立的只读入口。静态研究页使用 `docs/` 下的页面和数据，`legacy/` 保存历史代码。它们都不参与桌面启动。

## 共用代码如何处理数据

下图展示单个工作区内的流向。桌面版和网站分别实例化服务，图中没有跨端账本同步。

```mermaid
flowchart TB
  UI["工作台 UI · app / workbench / 各业务页"] --> Routes["webapp_routes · 路由及静态文件清单"]
  Routes --> State["AppState · 请求协调、调度、缓存与关闭"]
  State --> Config["ConfigStore · 按工作区加锁"]
  Config --> Book[("config.json · 组合、股票池、交易、现金与股息")]
  State --> Jobs["定时任务与手动更新"]
  Feeds["行情、汇率、指数与基金数据"] --> Market["行情适配与监测 · 标记来源及报价时间"]
  Jobs --> Market
  Jobs --> News["NewsMonitor / 市场异动扫描"]
  NewsSrc["公告、新闻、社交、手工录入"] --> News
  News --> Judge["规则或模型分析 · 方向资格与事件去重"]
  Judge --> DB[("monitor.db · 新闻、告警、异动、快照与日历")]
  Market --> DB
  DB --> Read["NewsStore.dashboard_inputs · 单次读取事务"]
  Read -->|可选缓存| Cache["ReadSnapshot · 按数据库与窗口复用"]
  Read -->|直接读取| Filter["webapp_signals · 标的、时间、相关性、去重"]
  Cache --> Filter
  Filter --> Display["语言过滤、分页、总览与标的详情"]
  Filter --> Verify["movement_assessment · 异动反推与证据对照"]
  Filter --> Holdings["持仓信号、风险提示与组合分析"]
  Book & Market --> Holdings
  Verify --> Events["事件中心与新闻流联动"]
  DB --> Cut["briefing_context · 独立取材"]
  Book & Market --> Cut
  Cut --> Freeze["briefing_evidence · 截稿筛选与晨间观点复核"]
  Freeze -->|同一反推算法| Verify
  Freeze & Verify --> Issue[("briefing.db · 分期冻结")]
  Issue --> Reader["主页摘要、全文、历史版本与 PDF"]
  Market --> Research["公司、估值、ETF、分钟及前向研究"]
  Disclosures["财报与发行商披露"] --> Research
  Research --> Ledger[("research.db / minute-research.db")]
  NewsSrc --> Sentiment["社交、政策与日频市场情绪"]
  Sentiment --> Mood[("情绪、社交和翻译缓存")]
  Sentiment -->|生成时的情绪快照| Issue
  Holdings --> Export["组合导出与复盘"]
```

| 领域 | 主要源码入口 | 关键约束 |
| --- | --- | --- |
| 启动与切页 | [webapp](../src/quant_news_monitor/webapp.py)、[路由](../src/quant_news_monitor/webapp_routes.py)、[工作台](../src/quant_news_monitor/ui/workbench.js)、[走势](../src/quant_news_monitor/ui/market_overlay.js) | 旧请求不能覆盖新组合。桌面静态资源采用明确清单。 |
| 行情与市场 | [行情](../src/quant_news_monitor/asset_quotes.py)、[分析](../src/quant_news_monitor/asset_signals.py)、[调度](../src/quant_news_monitor/asset_monitor.py)、[指数目录](../src/quant_news_monitor/index_catalog.py) | 行情、信号和调度单向依赖。图表仅读取目录。研究指纹包含行情和信号实现。 |
| 证券与账本 | [证券目录](../src/quant_news_monitor/security_master.py)、[持仓](../src/quant_news_monitor/portfolio_monitor.py)、[现金](../src/quant_news_monitor/portfolio_cash.py)、[交易](../src/quant_news_monitor/portfolio_trades.py) | 以市场和交易所限定的代码识别标的。成交明细和现金入账复用同一净现金额，未知费用与零费用区分。 |
| 事件与快照 | [读取事务](../src/quant_news_monitor/storage.py)、[范围](../src/quant_news_monitor/webapp_signals.py)、[证据](../src/quant_news_monitor/evidence_scope.py)、[反推](../src/quant_news_monitor/movement_assessment.py) | 一次数据库读取保证四项数据同版本。行情和其他独立服务有各自的时间戳。新闻与告警各最多读 10,000 条，异动最多 200 条。先筛选再分页，反推使用窗口内匹配记录。 |
| 研究与回测 | [ETF 研究](../src/quant_news_monitor/etf_research.py)、[短线](../src/quant_news_monitor/short_term.py)、[前向研究](../src/quant_news_monitor/forward_monitor.py)、[研究库](../src/quant_news_monitor/research_ledger.py) | 原始披露和行业展示分离。回测、模拟和期权学习保留各自业务入口。 |
| 情绪与简报 | [日频](../src/quant_news_monitor/daily_sentiment.py)、[取证](../src/quant_news_monitor/briefing_evidence.py)、[生成](../src/quant_news_monitor/briefing.py)、[阅读器](../src/quant_news_monitor/ui/briefing_reader.js) | 报告独立取材。保留生成时的读数、证据时间、缺项与版本，阅读和导出复用冻结内容。 |

## 本次结构检查

以 `c583faf` 为基线。静态统计覆盖 `src/quant_news_monitor` 顶层 Python 文件，依赖按来源模块与目的模块组成的有向边去重。第二种统计包括函数内和类型检查分支的导入。

| 指标 | 修复前 | 修复后 |
| --- | ---: | ---: |
| Python 模块 | 122 | 127 |
| 顶层直接导入边 | 401 | 340 |
| 全部显式导入边 | 527 | 463 |
| 仅统计顶层时的循环依赖组 | 0 | 0 |
| 纳入局部导入后的循环依赖组 | 5 | 0 |
| 路由模块的顶层项目依赖 | 38 | 10 |
| 工作台筛选模块的顶层项目依赖 | 37 | 4 |

[结构回归](../tests/test_system_architecture.py) 用 Python 语法树构建依赖图并做拓扑排序，同时核对桌面页面引用和静态文件清单。[数据读取回归](../tests/test_workbench_inputs.py) 覆盖并发写入、同码跨交易所、无效日期、分页和语言切换。

### 检查边界

导入图不能证明运行期回调、JavaScript 全局状态或外部数据源完全解耦。工作台仍使用共享脚本和页面状态，`AppState` 仍负责多个监测器的生命周期。后续若继续拆分，优先保持现有请求、缓存和授权行为，并用页面切换与工作区退役测试约束改动。
