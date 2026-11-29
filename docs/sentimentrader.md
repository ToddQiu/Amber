# SentimenTrader 数据入口

默认入口：市场监测 → SentimenTrader，直接显示无需 API 账号的公开日频曲线，详见 [网页日频情绪](daily-web-sentiment.md)。顶部情绪详情也可跳转到该页面。

下列为可选的完整订阅功能，入口为设置 → 中期资金情绪 → 数据与配置，或日频页「数据口径与其他数据源」中的配置按钮。

1. 取得官方 Data API 权限后，填写邮箱和密码。这里不使用 AI API Key。
2. 保存账号，再点击「读取订阅目录」。目录使用官方实际返回的 `chart_name` / `url`，不猜测指标 ID。
3. 搜索并勾选需要的指标，打开启用开关，保存指标选择。支持最多 100 项，包括 Smart / Dumb Money、差值、广度、SPY / 个股 / ETF / Gold Optix、趋势与相对趋势；具体是否可用由订阅决定。
4. 「同步数据」启动后台读取；页面显示原值、相邻有效期差值、最多 252 个有效期的样本内分位、原始数据日期。至少 20 期才显示分位，不冒充全历史分位或上涨概率。

只在查看数据面板时检查更新，正常间隔 5 分钟；强制同步至少间隔 30 秒，并发最多 4 个请求。没有配置或没有启用时不访问供应商，不调用任何模型 API。关闭窗口停止页面轮询，已发出的有限请求可正常完成。

每个登录账号独立保存配置与密码：Windows 使用当前用户 DPAPI；网站使用账号密钥加密。网站的 MH 成员使用各自凭据，不继承群组或管理员密码；目前不跨账号分发供应商指标。密码不进入 config.json、日志或响应。

历史缺值不填充，网络失败保留该会话上一次值及日期并标明失败。目录权限收回或更换账号后清除本地会话指标。当前缓存仅在服务进程内，未建立长期历史库。

## 当前范围

已实现账号配置、实际授权目录选择、官方读取接口和独立数据面板。尚无真实订阅可联调；不宣称指标已在线供应。未将这些数据纳入综合情绪权重、共享早晚报或 PDF，不改变已有分析。取得数据与相应分发权限后再接报告，并用可核实的发布时间做回测。

## 官方依据

- https://st-tools.sentimentrader.com/api-docs/data （HTTP Basic；固定 HTTPS 主机；兼容双层 JSON；拒绝认证重定向；实际访问 `getAllUserSelectedSymbols` 和 `getSymbolDataLimitDays`）
- https://sentimentrader.com/light-data-api （独立订阅）
- https://sentimentrader.com/education/sentiment-indicator/smart-money-confidence （日频专有指标）
- https://sentimentrader.com/terms （网站共享与报告分发范围需匹配授权）

公开说明页不提供最新读数；官方首页另外公开约一年的 Smart / Dumb Money 和 SPX 曲线，现已单独按日采集。该公开范围不等于完整订阅目录。Google Sheets 插件仍使用 Data API。未来若用公开行情自算趋势/广度，应标为 STock 自有指标，而非供应商的 Smart Money Confidence 或 Optix。
