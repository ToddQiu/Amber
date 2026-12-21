# 共享行情层（shared market-data layer）

状态：方案 + 只读回退已实现，**默认关闭，未部署、未迁移任何生产数据**。

## 问题（2026-12-21/22 生产只读实测）

`/var/lib/stock` 约 15G：`research.db` 5 份大副本（主 3.16G、3 成员
1.9–2.6G、群组 2.5G），`monitor.db` 5 份约 2.2G。无备份/WAL/缓存浪费，
空闲页约 0。隔离靠每成员/群组独立 workspace 目录 + 相对路径
`data/research.db`、`data/monitor.db`，公共行情数据因此整份复制。

dbstat：每份 research.db 约 70% `input_versions`（成员间 1806/1824/1824MB，
近乎一致）、`analysis_records` 256–980MB、`forecasts` 约 90MB；
monitor.db 主要是 `news_items` + `market_movements`。

## 表定性（代码证据）

`input_versions` 是混合表，**不能整表共享**，必须按 kind 白名单：

| kind | 写入处 | 定性 |
|---|---|---|
| `news` | `ResearchLedger.observe_news` | 公共：新闻快照 |
| `etf_holdings` | `etf_research` | 公共：ETF 底仓披露 |
| `forecast_inputs` | `create_forecast` | 公共：GOLD/BTC 预测输入上下文 |
| `investment_plan[:portfolio]` | `investment.save` | 私有：个人投资方案 |
| `research_card` | `save_card` | 私有：个人研究卡 |
| `valuation_model` | `save_valuation` | 私有：个人估值参数 |
| `portfolio_*[:portfolio]` | `portfolio_research` | 私有：持仓研究/绩效/导入/事件 |

其他表：

- `analysis_records`：新闻分析输出，metadata 含 `requested_model` 等
  成员侧模型选择，`input_id` 外键指向本地 `input_versions`。**私有**。
- `forecasts/forecast_entries/forecast_outcomes`：payload 含 `policy`/
  `engine`，cohort 由其哈希决定，不同成员配置可能不同。**本期私有**，
  同 cohort 共享留待后续单独评估。
- `rolling_cache`：portfolio/trump/fundamental 等滚动缓存，含私有
  portfolio kind。**私有**（本期不共享）。
- monitor.db `news_items`、`market_movements`：公共行情/新闻；
  `alerts`：成员提醒状态，私有。本期只定性，monitor 共享另行分期。

## 设计

- 新模块 `shared_layer.py`：kind 白名单分类 + `SharedResearchReader`
  （`mode=ro` 只读，私有 kind 一律返回空）。
- `ResearchLedger(path, shared_path=None)`：默认 None，行为与旧版完全
  一致（桌面单机模式不变）。配置共享路径后，`inputs()` /
  `latest_payloads()` 仅当本地该公共 kind 为空时回退读共享库，
  本地有数据时永不合并/覆盖，写入路径不变。
- 配置：`storage.shared_research_database`（可选，缺省关闭），
  `monitor.py` 透传。hosted 多成员接线（每成员 config 注入共享路径）
  在生产迁移阶段做，本 PR 不改 hosted 行为。

## 迁移与回滚（生产执行前必须另行批准）

1. 停写窗口或只读快照下，先整库备份每个 workspace 的 research.db。
2. `scripts/migrate_shared_layer.py` 默认 dry-run 只报行数；
   `--apply` 必须同时带 `--confirm-shared-layer` 与 `--backup-dir`，
   源库以 `mode=ro` 打开，只复制白名单 kind，绝不删源行。
3. 给成员 config 设置 `shared_research_database` 指向共享库，
   页面逐项验证（新闻、ETF 穿透、预测）后再考虑回收本地公共行
   （回收是独立步骤，需单独备份 + VACUUM 计划）。
4. 回滚：去掉 config 里的共享路径即恢复旧行为；本地数据未删前
   无任何数据损失。共享库文件可直接删除。

## 预计节省

只共享 `input_versions` 公共 kind + monitor 公共表约省 9G；
`forecasts` 若后续确认可共享，15G 可压到约 4G。实际值取决于
公共 kind 在 `input_versions` 中的占比，迁移 dry-run 会给出准确行数。

## 未验证项

- 生产各 kind 的真实行数/占比（需在服务器跑 dry-run，本 PR 未碰生产）。
- hosted 模式下每成员 config 注入共享路径的接线与权限验证。
- `analysis_records.input_id` 在本地公共行回收后的引用完整性
  （回收步骤必须保留被分析/预测引用的行，或先改引用模型）。
