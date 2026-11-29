# STock 使用说明验收记录

验收日期：2026-10-11。适用工程：`0.6.1-direct`。手册包含 Windows 桌面版和公开来源直连小程序；本记录不作为微信审核、真机联网或正式发布证明。

**结论：** 本轮 396 项 Python 测试、69 项桌面界面测试、69 项小程序测试通过；10 组桌面实际操作和 61 个小程序浏览器布局案例通过。手册已生成网页版及 14 页 PDF，并检查全部渲染页。外部来源和系统通知等尚未验收的能力在手册中明确限定，不能把本地通过记录当作无条件在线可用保证。

## 验收环境与数据隔离

- 工作目录：`D:\RelocatedUserData\Documents-Quantify`。
- 桌面操作使用真实本地 HTTP 服务、真实 SQLite 和无头 Edge，但服务配置来自 `tests/research_ui_fixture.py` 的临时目录，端口随机分配。
- 持仓、消息、研究和 ETF 文件均标为练习或合成数据，不是真实市场资料。没有清空或修改用户真实持仓和研究库。
- 小程序逻辑测试执行实际页面处理函数及服务代码，微信存储、剪贴板、文件等接口由测试桩替代；不是手机上的微信运行时。
- 布局案例把 WXML/WXSS 转为浏览器代理页面；检查溢出、图像和图表，不等于微信编译或真机兼容验收。
- 本轮启动依赖检查仅执行 `-CheckOnly`，并读取桌面 STock 快捷方式属性；没有代替用户双击正式窗口、触发真实通知或开启采集。

## 实际执行结果

| 检查 | 结果 | 可核对证据 |
| --- | --- | --- |
| Python 全套单元与本地集成测试 | 396 通过，`Ran 396 tests in 78.919s`，`OK` | [python-tests.txt](qa/python-tests.txt) |
| 桌面界面规则、异步与边界测试 | 69 通过，0 失败 | [desktop-ui-tests.txt](qa/desktop-ui-tests.txt) |
| 小程序页面、服务与手册示例 | 69 通过，0 失败 | [mini-tests.txt](qa/mini-tests.txt) |
| 桌面浏览器 + HTTP + SQLite 操作 | 10 组通过，无页面异常或错误 toast | [desktop-workflows.json](qa/desktop-workflows.json) |
| 小程序浏览器布局代理 | 61 案例通过 | [运行输出](qa/mini-layout.txt)、[逐案例报告](../wechat-release/qa-public/layout-report.json) |
| 启动依赖 | `Startup check passed` | `start_desktop_app.ps1 -CheckOnly` 的实际输出；生产目录只更新启动检查日志 |
| STock 快捷方式 | 指向当前目录的启动脚本，工作目录正确 | 本轮读取 `C:\Users\X1\Desktop\STock.lnk` 的 TargetPath、Arguments、WorkingDirectory、Description |
| HTML 手册 | 12 章；1440 / 390 宽度无横向溢出，图片加载成功 | [桌面截图](qa/manual-1440.png)、[窄屏截图](qa/manual-390.png) |
| PDF 手册 | 14 页全部渲染；文本未越界；示例数值保留 | [结构检查](qa/pdf-check.json)、[全部页面缩略图](qa/pdf-contact.png)、`qa/pdf-page-01.png` 至 `14.png` |

Python 输出中的 HTTP 429 资源清理提示、快照读取/写入警告来自模拟失败路径；完整结果为 `OK`，不能据这些测试日志推断实际来源正在限流。PDF 文本提取工具有 FontBBox 元数据警告，页面渲染、可见中文字形及文本边界检查均通过。

## 手册操作与证据对应

| 手册部分 | 已执行的操作或逻辑检查 | 没有替代的验收 |
| --- | --- | --- |
| 打开与导航 | D01 连接及标题；D08 全部 11 个桌面视图、8 个研究子页；启动依赖与快捷方式属性 | 用户实际双击窗口、微信手机启动 |
| 持仓与本金 | D02 新增、加仓、减仓、本金保存和排序；D03 取消清空；D09 确认清空仍保留本金及研究 | 券商账户、实时市值、真实交易账单 |
| 手机资产示例 | M01 通过实际编辑器保存，验证 `6400.00 CNY`、`36.00%`、浮亏 `100 USD` 及缺失今日盈亏 | 有网络报价覆盖手填价时，不保证仍为该示例金额 |
| 新闻与原文 | D07 手工消息保存、分析、详情链接及筛选记忆；M03 复制链接、生成待核验研究线索 | 来源网页打开、全文读取、实时中文翻译与手机剪贴板 |
| 股票池 | D10 新增股票、保存后表单清空并刷新监测池 | 新增目标的外部消息实际抓取 |
| 研究版本 | D04 真实保存 v1、复盘保存 v2、打开原始记录；M02/M03 版本与线索角色；小程序所有研究子页测试 | 云端共享、两端自动同步、研究结论有效性 |
| ETF | D06 真实 CSV 上传、解析、选择 IGV、导出；两端权重、交集、缺失快照及小程序 Excel 解析测试 | 正式持仓文件今天仍有效、微信实际选文件/分享文件 |
| AI 产业 25 / 财报 | D05 25 对象及搜索；目录、财报筛选、MS/MSFT 归属、美国东部日期联动测试 | 财报日程最新性、手机刷新取得新年度财报全文 |
| 四资产 / 韩股 / 图表 | 单位、缺失/过期报价、独立公司归属、图表失败保留、技术指标、ADR 输入及布局检查 | 真实最新报价、全部证券历史行情、韩国节假日日历、ADR 证券条款 |
| 社交 / 提醒 | 原文保存、明确表态筛选、异步与来源状态逻辑；页面导航和阈值保存处理函数 | 自动开通社交平台、Windows 实际通知、微信后台推送 |
| 前向记录 / 统计 | 模拟时钟、缺失窗口、费用与 Brier 测试；相关研究页面和归档测试 | 现场等待 15 分钟 / 1 小时 / 24 小时并取得真实结算报价 |
| 备份与记忆 | M02 备份、清空、恢复；不合法文件拒绝、筛选记忆、私有分享隔离测试 | 手机真实文件选择、系统清除数据后的恢复、电脑全库一键恢复 |

桌面实际操作截图在 `qa/desktop-*.png`。ETF 练习导出在 [practice-igv-export.csv](qa/practice-igv-export.csv)，不要导入用户正式研究库覆盖 IGV 资料。

## 本轮修复的真实问题

截图检查发现三个异步表单使用 `event.currentTarget.reset()`：新增持仓、加入股票池和手工消息。浏览器结束事件派发后，`currentTarget` 会变成 `null`；请求虽已保存，页面却弹出 `Cannot read properties of null (reading 'reset')`，后续成功提示与刷新也被打断。

修改文件：`src/quant_news_monitor/ui/app.js`。三个处理函数均在请求前保存表单元素，请求后复用它，未修改 API、金额计算或数据格式。

```diff
 event.preventDefault();
-const form = new FormData(event.currentTarget);
+const formElement = event.currentTarget;
+const form = new FormData(formElement);
 // 原有保存请求不变
-event.currentTarget.reset();
+formElement.reset();
```

回归检查新增了保存后字段为空的断言，同时监视错误 toast，不再只用“数据库已有记录”判断成功。修复后 10 组实际操作通过，`errors` 和 `errorToasts` 均为空；新闻详情截图中是正常保存提示。

## 复现命令

在项目根目录的 PowerShell 执行。Node 路径为本机已有运行时，不要求安装新依赖。

```powershell
# 后台测试；discover 让历史测试之间的导入路径保持一致。
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p "test_*.py"

# 小程序逻辑与三个手册练习。
& 'D:\RelocatedDevTools\Node.js\node.exe' --test tests/test_miniprogram.cjs tests/test_mini_direct.cjs tests/test_mini_parity.cjs tests/test_mini_complete.cjs tests/test_mini_news.cjs tests/test_manual_examples.cjs

# 桌面界面边界与异步回归。
& 'D:\RelocatedDevTools\Node.js\node.exe' --test tests/test_asset_ui.cjs tests/test_etf_ui.cjs tests/test_earnings_ui.cjs tests/test_earnings_links_ui.cjs tests/test_chart_ui.cjs tests/test_instrument_briefs_ui.cjs tests/test_workflow_ui.cjs tests/test_social_ui.cjs tests/test_sentiment_sort_ui.cjs

# 临时数据库里的桌面操作；不使用用户 config.json / data/。
& 'D:\RelocatedDevTools\Node.js\node.exe' -e 'process.env.NODE_PATH="C:/Users/X1/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules";require("node:module").Module._initPaths();require("./tests/check_manual_workflows.cjs");'

# 小程序浏览器布局代理，不是微信真机。
& 'D:\RelocatedDevTools\Node.js\node.exe' -e 'process.env.NODE_PATH="C:/Users/X1/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules";require("node:module").Module._initPaths();require("./tests/check_miniprogram_layout.cjs");'

# 只检查启动依赖，不启动正式窗口。
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start_desktop_app.ps1 -CheckOnly
```

运行浏览器操作和布局检查需要本机 Edge、已有 Playwright 模块及项目虚拟环境。再次执行会更新相应验收截图和结果文件，不会更新正式持仓数据。

手册生成器为 `scripts/render_user_guide.cjs`，使用相同 Node 模块加载方式；PDF 全页检查为 `scripts/check_user_guide_pdf.py`，需先以 Poppler 渲染全部页，并使用有 `pypdf`、`pdfplumber` 和 Pillow 的 bundled Python。不是由文本提取成功直接判定排版合格：本轮已目视检查全部页面缩略图、资产表格整页及网页版窄屏和桌面新闻截图。

## 改动范围与回退

| 文件 | 原因 |
| --- | --- |
| `docs/manual/STock_User_Guide.md` | 手册源文，按当前实际功能和两端边界编写 |
| `docs/manual/STock_User_Guide.html`、`output/pdf/STock_User_Guide_0.6.1.pdf` | 可直接阅读及打印分享的产物 |
| `docs/manual/Verification.md`、`docs/manual/qa/` | 可复查结果、练习文件和截图 |
| `README.md` | 增加手册及验收记录入口 |
| `tests/check_manual_workflows.cjs`、`tests/test_manual_examples.cjs` | 不碰用户数据的操作和示例回归 |
| `scripts/render_user_guide.cjs`、`scripts/check_user_guide_pdf.py` | 可重复生成与检查文档 |
| `src/quant_news_monitor/ui/app.js` | 修复三个表单异步保存后的错误提示 |

没有更换数据源、启用云托管、购买 API、上传私人数据或执行正式发布。当前仍是已上传开发版、未正式上线；历史发布结果另见 [0.6.1 发布记录](../wechat-release/qa-public/release-0.6.1.md)。

工程没有 Git 元数据，不提供无法执行的 Git 回退命令。文档改动可独立移除新增手册入口及产物，不影响账户数据。表单修复可按上面的三个小 diff 逐一反向修改，但会重新引入已确认的错误，不建议回退。任何回退都不要替换 `config.json`、`data/` 或用户正在写入的 SQLite 文件。
