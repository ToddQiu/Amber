# P0 + P1 修复说明（分支 fix/p0-p1-news-sync）

基于 main `2f3d9d5b`（2026-11-30）。只改代码与测试，不动线上数据、不改任何密码/密钥。
**重要：仓库 deploy/README 明确说不要默认 GitHub 提交就是最新版本，线上站是手动部署。**
上线前必须先在雨云服务器上把 `/opt/stock` 的代码与本分支逐文件比对，确认线上跑的确实是这份代码；
如果服务器上的代码比 GitHub 新（或有未推送的本地修改），先把那份代码合进来再部署，否则本分支会覆盖线上改动。

## 根因（实测确认）

- Google News RSS 被限流：检测间隔 60 秒被直接当作各源缓存 TTL（`runtime.build_sources`
  把 `news_interval_seconds` 传给 `cache_seconds`），每轮对 69 只标的各发 1 个请求，
  Google 英文 + 中文两个源并行 8 线程突发，news.google.com 回 429，
  再触发 300 秒以上的整站退避。失败时没有任何缓存可用，整轮新闻直接报错。
  现场验证：Yahoo chart API 对未登录请求回 429；Google RSS 单次请求本身是通的。
- 翻译乱码：`translation_is_safe` 只拦 3–16 字重复块，拦不住单字重复（“黄黄黄”）
  和长度坍缩（长标题译成几个字）；翻译队列无上限，待翻译积压到 637 条。
- 指数报价：美股指数盘外只走 Yahoo chart（已 429），CNBC 只在常规时段尝试；
  上证/科创 50 只有腾讯一个源；KOSPI 只有 Naver 轮询一个源。
  现场验证：CNBC 实时接口正常；Naver 日线接口正常；新浪行情接口正常（需 Referer 头）；
  Eastmoney push2 在本机不通，未采用。

## 改了什么

### P0-1 新闻限流（修好）
- `news_transport.py`：同一 host 请求起始间隔 ≥0.35 秒（只锁 host 级 pacing 锁，
  不影响其他源）；退避中或请求失败时，有上次成功内容就返回旧内容（stale），
  文章时间戳保留，不伪装成新数据；无缓存时仍按原样报错。
- `sources.py`：Google RSS 默认缓存 900 秒、Yahoo/Bing 600 秒；Google 采集并发从 8 降到 3。
- `runtime.py`：缓存时间取 `max(检测间隔, 900/600)`，不再把 60 秒检测间隔当缓存。
- `config.py`：新闻检测间隔下限 300 秒（`MIN_NEWS_POLL_SECONDS`），60 秒一轮改为最少 5 分钟一轮。
- `monitor.py`：跨源去重（同一标题 + 同一文章链接 + 同一天只留一份，之前按 fingerprint
  去重会因标的不同、跳转链接不同而失效）；源错误按源聚合为一行（“部分失败（69 项）: …”），
  不再把 69 条逐标的警告全推到顶部横幅，完整明细仍留在源错误与数据诊断页。

### P0-2 翻译与去重（修好，专有名词误译除外）
- `news_translation.py`：`translation_is_safe` 增加单字连写 ≥3、双字单元连写 ≥3、
  长标题译文长度坍缩（< 原文词数 2/3）三条拒绝规则；另修了 `numeric_facts` 不认
  "percent" 拼写的问题（"$39 billion" 仍会被数字校验拦下，不会变成 39 美元）。
  翻译队列加了上限：待处理 ≥200 时不再排队摘要，≥400 时标题也不再排队，返回 waiting，
  界面继续显示英文原文。已验证“黄黄黄”及长度坍缩例子被拒绝，正常译文通过。
- 未修：专有名词误译（如 Jensen Huang 译成“黄詹森”）靠通用规则拦不住，需要人名/公司名
  术语表，后续再做；本分支不编造任何术语映射。

### P0-3 首屏 20–30 秒空白（部分修好）
- 上述缓存 + 降频使重复导航/刷新基本走缓存命中（实测第二轮采集 0.01 秒）；
  前端已有的启动快照预览（`startup_memory.js` + `SnapshotStore`）本来就会先显示上次快照。
- 仍剩：服务器重启后的第一轮全量采集仍需一次慢速同步（Google 首轮约 69 个请求，
  pacing 下约 25 秒），这是后台任务，不阻塞快照显示；如需进一步优化，应把首次采集
  改成按标的分批预热，本分支未做。

### P0-4 指数报价全是“--”（修好，未在服务器上验证）
- `public_quotes.py`：`cnbc_us_price` 增加 `allow_stale` 参数，盘外可接受上次收盘（标注 delayed）。
- `index_monitor.py`：
  - 美股指数：常规时段 CNBC 优先、Yahoo 兜底；盘外 Yahoo 优先、CNBC（stale）兜底。
    只有网络层失败（429/连接中断）才换源；Yahoo 返回无效数据时直接报错，绝不换源凑数。
  - 上证/科创 50：腾讯失败时走新浪行情接口（GBK 解码，需 Referer 头），来源标注为新浪。
  - KOSPI：轮询接口 transport 失败时走 Naver 日线接口取上次收盘（标注 delayed）；
    轮询返回无效数据（错 identity/坏价格/无时区时间戳）时直接报错，不兜底。
    注意：Naver 日线接口默认只返回最近 1 天，兜底时 `previous_close` 为空、涨跌幅不显示，
    这是有意不编造。
- 以上回退链路已在本机用真实网络验证通过（上证 3652.7078、KOSPI 5351.09、Google RSS 正常）。
  **必须在雨云服务器上再验证一次**（服务器出口 IP 与本机不同，Yahoo/CNBC/腾讯/新浪的
  可达性可能不同）。
- 另：测试中发现“刷新指数快照”按钮禁用只是刷新进行中的正常状态（`pending` 时禁用），
  不是 bug，未改。

### P1-5 AI/PDF 因未配 Key 被禁用（已澄清，未改密钥逻辑）
- 核实：持仓页的 `pw-ai-config` 提示与各导出按钮的 title 本来就写明了“在设置中填写
  API Key”，不是无声失效；本分支只给早报 PDF 按钮（`index.html`）补了同样的 title 说明。
  不索要、不写入任何真实 Key；Key 仍由用户本人在设置页填写。

### P1-6 导航与重复组合（修好）
- 左导航“持仓组合”改名“组合列表”（它打开的确实是组合列表页），总览页的入口按钮同步改名；
  组合页眉从“团队持仓”改为“组合列表”。
- `portfolio_books.js`：多个同名“默认组合”在列表里显示为“默认组合 1/2/3”，不再出现
  三张完全相同的卡片。

### P1-7 导出无进度提示（修好）
- `app.js` `exportPortfolioSnapshot`：导出期间按钮文字改为“正在生成复盘…”，完成后恢复原样
  （之前只有禁用状态，没有可见文字变化）。

### P1-8 高危操作与日期占位（部分已存在，补了缺的）
- 核实：“清空持仓”本来就有 `window.confirm` 二次确认（含“原持仓将先备份”说明），
  本分支未重复加。
- 新增：保存本金时如与已保存本金不同，先弹确认框显示旧值 → 新值。
- 新增持仓弹窗的“实际成交日期”默认填当天（之前 `form.reset()` 后为空，个别浏览器
  显示为 0/0/0；调整弹窗本来就有当天默认值）。

### P1-9 研究/标的资料为空（核实，无代码改动）
- 核实：缺失状态本来就明确标注（“尚无核实资料，不根据新闻、名称或情绪猜测业务”，
  各字段显示“未填写”），符合不编造原则；内容缺失是数据问题不是代码 bug，本分支不编造
  任何研究内容，未改这部分。

## 测试

- 新增 `tests/test_news_transport_stale.py`（退避时返回旧内容、无缓存时报错、TTL 内零请求、
  host pacing）、`tests/test_news_translation_safety.py`（乱码拒绝、数字校验、队列上限）、
  `tests/test_news_monitor_dedup.py`（跨源去重、错误聚合）。
- 调整 `tests/test_index_monitor.py`、`tests/test_index_live_sessions.py`：在 fixture 测试里
  把 CNBC mock 掉。原因：指数报价测试用固定时间 + Yahoo fixture，但代码在美股盘中会先调
  真实 CNBC，导致测试结果随一天中的时间变化（已实测到 1/5 与 4/5 两种结果）；mock 后
  测试与时间无关。另把 KOSPI/Yahoo 的兜底收紧为仅 transport 失败才换源，无效数据直接报错，
  与上述测试的原有断言一致。
- 本机运行（venv，pytest 9.2）：`test_monitor / test_news_impact / test_index_monitor /
  test_index_live_sessions / test_index_outlook / test_index_references / test_index_selection /
  test_cutoff_realtime_quotes / test_quote_source_sessions / test_us_sessions /
  test_us_full_day_quotes / test_asset_quote_reliability / test_sources` 及 3 个新测试文件，
  共 **159 passed，411 subtests passed，0 failed**。
- 未跑：Node 端 UI 测试（`.cjs`，本机无对应 harness 配置）、`test_webapp.py` 全量
  （只跑了它被 `test_monitor` 间接用到的部分）、桌面端打包测试。JS 改动只做了
  `node --check` 语法检查。

## 手动上线步骤（雨云服务器，systemd + 宝塔 Nginx）

1. **先备份，再动代码。** 停服务前备份数据目录（账号、持仓、研究记录都在 SQLite/workspace
   卷里）与配置、证书；确认备份文件可读、非空。
   **绝对不要执行 `docker compose down -v`（会删数据卷）。** 如用 `down` 只用不带 `-v` 的。
2. **先比对线上代码。** 在服务器上把 `/opt/stock` 的代码与本分支逐文件比对（至少比对
   上面“改了什么”列出的文件）。如果服务器代码比 GitHub 新，或有未推送的本地修改，
   先合进来再部署，不要直接覆盖。
3. 取本分支代码到服务器（`git fetch` 后切到 `fix/p0-p1-news-sync`，不要直接合 main），
   按 `deploy/README.md` 的流程重启服务（systemd 服务重启，不是重新构建整个上线包，
   除非确认需要）。
4. 验证（只读为主）：打开总览与 Todd 组合，确认持仓数量、现金、本金与上线前一致；
   打开事件中心，确认顶部 Google 新闻失败横幅消失或只剩个位数、且新闻正常显示；
   打开指数监测，确认 5 个指数有价或明确标出源不可用；点一次“导出复盘”，确认按钮
   显示“正在生成复盘…”并正常下载。
5. 观察一轮（约 10 分钟）：确认新闻检测间隔变为 300 秒、Google 不再报 429 退避；
   如仍有失败，先在设置里确认 Google RSS 开关状态，再看数据诊断页的技术详情。
6. 回滚：如上线后异常，先恢复第 1 步的备份并重启旧版本服务；不要在未备份的情况下
   反复重启或重建容器。
