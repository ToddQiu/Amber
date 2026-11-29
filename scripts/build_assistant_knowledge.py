"""Build the small assistant reference index from the actual backtest manual."""
import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


class Sections(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.parts, self.heading = [], [], []
        self.inside = self.title = False

    def handle_starttag(self, tag, attrs):
        if tag == "section":
            self.inside, self.parts, self.heading = True, [], []
        if tag == "h3":
            self.title = True

    def handle_endtag(self, tag):
        if tag == "h3":
            self.title = False
        if tag in {"p", "li", "dd", "dt"}:
            self.parts.append("\n")
        if tag == "section" and self.inside:
            self.rows.append(("".join(self.heading), "".join(self.parts).strip()))
            self.inside = False

    def handle_data(self, data):
        if self.inside:
            (self.heading if self.title else self.parts).append(data)


def build(node):
    data = json.loads(subprocess.check_output([node, "-e",
        "process.stdout.write(JSON.stringify(require('./src/quant_news_monitor/ui/backtest_learning.js')))"], cwd=ROOT))
    rows = []

    def add(key, title, text, tags, view="backtest", tab="rules", source="STock 内置手册"):
        rows.append(dict(id=key, title=title, text=text.strip(), tags=tags,
                         view=view, tab=tab, source=source, version="2026-10-24 / stock-daily-v1"))

    add("backtest-intro", "回测系统是什么", "回测是把预先写好的投资规则放到历史行情中，按约定的成交和费用假设模拟执行，再核对收益和风险。它检验历史表现，不预测或保证未来赚钱。STock 当前是单标的、只做多、无杠杆的日线回测，不是交易执行器。信号在当日收盘形成，下一条日线收盘成交，不是次日开盘。先在回测工作台运行教学案例，再更新真实日线、检查数据、运行并保存快照。", "回测 回測 backtest 原理 是什么 入门 怎么用", tab="tutorial")
    for key, (title, body) in data["help"].items():
        add("bt-" + key, title, body, key + " " + title)
    for tab in ("tutorial", "rules"):
        parser = Sections()
        parser.feed(data[tab])
        for i, (title, body) in enumerate(parser.rows):
            add(f"{tab}-{i}", title, body, title, tab=tab)
    finance = [
        ("pe", "市盈率 PE", "市盈率通常为股价除以每股收益，或市值除以对应净利润。TTM使用过去十二个月盈利，预测PE使用预期盈利，二者不能混比。亏损时负PE或缺失PE通常不适合普通高低排序。低PE可能反映较弱增长、周期高点盈利或更高风险，不等于便宜。比较同行时需同口径、同日期，并看盈利质量、负债与增长。", "市盈率 市盈率 PE 估值 便宜"),
        ("dividend", "股息率、每股股息与派息率", "每股股息是每一股分到的现金金额。股息率通常是某一年度或过去十二个月每股股息除以当前股价，衡量相对股价的分红回报水平，不直接衡量分红稳定性；预测和历史口径须区分。派息率通常是用于股息的金额占对应盈利的比例，不是股息率。股价下跌也可能令股息率升高；负利润或一次性分红会让派息率难以解释。单一比率不能证明分红稳定或可持续，需核对现金流、债务与分红政策。", "股息 股息率 分红 派息 派息率 dividend yield payout"),
        ("etf", "ETF 与底层持仓", "ETF是一篮子资产的基金，其表现取决于跟踪标的、权重、费用和跟踪误差。两只名称不同的ETF可能持有相同公司，组合中同时持有并不一定分散风险。底层重叠分析须用明确日期的成分权重，现金、衍生品及缺失持仓需单列；不能把旧披露当成实时完整持仓。折溢价是交易价格相对单位净值的偏离，不等于基金收益。", "ETF 基金 底层 重叠 折溢价"),
        ("correlation", "持仓相关性", "相关系数衡量两组收益序列的线性共同变动，通常介于-1和1之间。需要同频率、对齐日期的历史收益，只有持仓数量和成本不能计算。不能拿价格水平直接代替收益率。样本不足、币种口径不同或历史缺口会影响结论；低历史相关不保证危机中仍分散，也不证明因果。", "相关性 相关系数 關聯 correlation 历史 研究历史"),
        ("concentration", "组合集中度与仓位", "单一持仓权重通常为该资产市值除以所采用的组合总值。前五大权重为五个最大持仓权重之和。需明确是否包含现金、是否已统一基础币种、缺失报价如何处理。行业权重还取决于分类和ETF穿透覆盖；集中度告警是风险观察，不是自动调仓指令。未估值资产不能当作零而给出确定结论。", "仓位 仓位线 最大 前五 集中度 行业 配比"),
        ("expectations", "预期与信息是否已经定价", "过去7日涨幅、未来14日事件和新闻热度可以形成研究假设，但不能单凭上涨推断有人提前知情，也不能单凭公开讨论多认定充分定价。应记录事件时间、首次可见时间、可核对的一致预期、价格与成交量，再冻结假设做费用后检验。没有一致预期基准，不应称为超预期；未校准的情绪分数不是上涨概率。", "事件 7日 14日 预期 反推 超预期 热度 充分定价 情绪"),
        ("risk", "止损线不等于最大亏损保证", "止损线是预先定义的风险阈值。提醒与实际成交是两回事；跳空、停牌、流动性和费用都可能扩大亏损。STock提供观察与提醒，不替用户向券商下单；本回测的收盘停损在下一条日线收盘才模拟退出。需要把风险金额、仓位和可承受损失一起考虑，不能把设置5%理解为一定最多亏5%。", "止损 止損 风险 自动交易 下单 保证"),
        ("scope", "助手能力与隐私", "本地助手解释金融基础、STock用法与主动附加的回测摘要；不联网获取最新价格，不预测确定收益，不替用户操作资金或持仓。只检索本地知识库，回答可能出错，应核对手册原文。模型仅在提问时加载，空闲3分钟后释放。对话不写入磁盘；页面刷新或切换组合清空本页记录，服务内存回答最多保留10分钟。每问独立回答，没有长期记忆。", "助手 模型 能力 隐私 你能做什么 最新 实时",),
    ]
    for key, title, body, tags in finance:
        add(key, title, body, tags, view="", tab="", source="STock 金融基础说明（教育用途）")
    add("portfolio", "持仓组合与基础货币", "先进入持仓组合，再打开一个组合管理持仓。组合名称可自定义；证券名称应按市场与代码识别，不使用自定义证券别名。交易币种与组合基础货币不同：前者随证券市场报价，后者用于汇总折算。汇率或报价不足时，应检查来源时间，不把缺失数据当成0。本金变动含出入金，不等于投资收益；收益率计算需说明分母和现金流处理。", "持仓 组合 资产 本金 基础货币 美元 币种 名称 代码 AAPL", view="portfolio", tab="")
    add("freshness", "行情与新闻更新失败", "刷新并不保证来源可用。先看来源时间与数据状态；休市应保留最近有效收市数据并标记，不能伪装实时。网络中断时保留的报价是旧估值。回测需要日线，实时价格不能代替历史序列。新闻发布日期、采集时间、分析时间含义不同；采集频率也不等于来源每秒产生新资讯。", "刷新 更新 失败 待获取 网络 VPN 休市 数据 时间 新闻", view="settings", tab="")
    return {"version": "2026-10-24", "documents": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node", default="node")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = ROOT / "src/quant_news_monitor/assistant_knowledge.json"
    content = json.dumps(build(args.node), ensure_ascii=False, indent=2) + "\n"
    if args.check:
        if path.read_text(encoding="utf-8") != content:
            raise SystemExit("Assistant knowledge is out of sync with the manual")
        print("Knowledge matches current manual")
    else:
        path.write_text(content, encoding="utf-8")
        print(path)
