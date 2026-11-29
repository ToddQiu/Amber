"""Reconstruct dated public-price signals; select on train/validation, report untouched test.

Run: python scripts/backtest_market_mood.py --output artifacts/mood-backtest-20261121
Historical bars are reconstructed today, not archived intraday quotes or news.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from datetime import datetime, timedelta, timezone, date
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from quant_news_monitor.market_sessions import SessionCalendar, MARKETS
from quant_news_monitor.market_mood_offhours import price_signal

UTC = timezone.utc
SYMBOLS = {"CN": "000300.SS", "HK": "^HSI", "US": "^IXIC", "KR": "^KS11"}
CALENDAR = SessionCalendar()


def download(url, folder):
    path = folder / (hashlib.sha256(url.encode()).hexdigest()[:20] + ".json")
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))["data"]
    for attempt in range(2):
        try:
            with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=25) as response:
                data = json.load(response)
            break
        except HTTPError:
            raise
        except URLError:
            if attempt:
                raise
    path.write_text(json.dumps({"url": url, "retrieved_at": datetime.now(UTC).isoformat(), "data": data}, ensure_ascii=False), encoding="utf-8")
    return data


def stock_history(market, cache, now):
    if market == "CN":
        raw = download("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000300,day,,,2000,qfq", cache)
        rows = [(r[0], *map(float, (r[1], r[3], r[4], r[2]))) for r in raw["data"]["sh000300"]["day"]]
        source = "Tencent 沪深300"
    elif market == "KR":
        raw = download("https://api.stock.naver.com/chart/domestic/index/KOSPI?periodType=month&range=60", cache)
        if raw.get("code") != "KOSPI" or raw.get("periodType") != "month":
            raise ValueError("KOSPI identity mismatch")
        rows = [(datetime.strptime(r["localDate"], "%Y%m%d").date().isoformat(),
                 *[float(r[k]) for k in ("openPrice", "highPrice", "lowPrice", "closePrice")]) for r in raw["priceInfos"]]
        source = "Naver KOSPI"
    else:
        from urllib.parse import quote
        symbol = SYMBOLS[market]
        errors = []
        for host in ("query2", "query1"):
            try:
                raw = download(f"https://{host}.finance.yahoo.com/v8/finance/chart/{quote(symbol, safe='')}?range=5y&interval=1d", cache)
                result = raw["chart"]["result"][0]
                if result["meta"]["symbol"] != symbol or result["meta"]["instrumentType"] != "INDEX":
                    raise ValueError("Index identity mismatch")
                zone = ZoneInfo(MARKETS[market]["timezone"])
                values = result["indicators"]["quote"][0]
                rows = [(datetime.fromtimestamp(t, zone).date().isoformat(), *[values[k][i] for k in ("open", "high", "low", "close")])
                        for i, t in enumerate(result["timestamp"])]
                source = "Yahoo Finance " + symbol
                break
            except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
                errors.append(str(exc))
        else:
            raise RuntimeError(str(errors))
    bars = []
    for day, opening, high, low, closing in rows:
        if not all(isinstance(v, (float, int)) and math.isfinite(v) and v > 0 for v in (opening, high, low, closing)):
            continue
        session = CALENDAR.session(market, date.fromisoformat(day))
        if session and session.close < now and low <= min(opening, closing) <= max(opening, closing) <= high:
            bars.append({"date": day, "open": opening, "high": high, "low": low, "close": closing,
                         "opens": session.open.timestamp(), "closes": session.close.timestamp()})
    bars.sort(key=lambda r: r["closes"])
    if len(bars) < 500 or len({r["date"] for r in bars}) != len(bars):
        raise ValueError(f"{market}: insufficient or duplicate historical data")
    return bars, source


def crypto_history(coin, start, end, cache):
    cursor, stop = int(start.timestamp()*1000), int(end.timestamp()*1000)
    bars = []
    while cursor < stop:
        url = f"https://data-api.binance.vision/api/v3/klines?symbol={coin}USDT&interval=4h&limit=1000&startTime={cursor}&endTime={stop-1}"
        raw = download(url, cache)
        if not isinstance(raw, list):
            raise ValueError("Binance candle format mismatch")
        if not raw:
            break
        for r in raw:
            values = list(map(float, r[1:5]))
            if not all(math.isfinite(v) and v > 0 for v in values) or not values[2] <= min(values[0], values[3]) <= max(values[0], values[3]) <= values[1]:
                raise ValueError("Invalid crypto OHLC")
            bars.append({"opens": r[0]/1000, "closes": r[6]/1000, "open": values[0], "high": values[1], "low": values[2], "close": values[3]})
        following = int(raw[-1][0]) + 14400000
        if following <= cursor:
            raise ValueError("Non-advancing crypto pagination")
        cursor = following
    return bars


def future_outcomes(stocks, cutoff):
    """Targets start at the first real opening after the signal; missing sessions reject rows."""
    result, ends = {}, []
    for market, bars in stocks.items():
        i = bisect_right([r["opens"] for r in bars], cutoff)
        if i == 0 or i+4 >= len(bars):
            return None
        expected = CALENDAR.next(market, datetime.fromtimestamp(cutoff, ZoneInfo(MARKETS[market]["timezone"])).date())
        same_day = CALENDAR.session(market, datetime.fromtimestamp(cutoff, ZoneInfo(MARKETS[market]["timezone"])).date())
        if same_day and same_day.open.timestamp() > cutoff:
            expected = same_day
        if bars[i]["date"] != expected.date.isoformat():
            return None
        for first, second in zip(bars[i:i+4], bars[i+1:i+5]):
            if CALENDAR.next(market, date.fromisoformat(first["date"])).date.isoformat() != second["date"]:
                return None
        result[market+"_gap"] = (bars[i]["open"] / bars[i-1]["close"] - 1)*100
        for horizon in (1, 5):
            result[f"{market}_{horizon}d"] = (bars[i+horizon-1]["close"] / bars[i]["open"] - 1)*100
        ends.append(bars[i+4]["closes"])
    for horizon in ("1d", "5d", "gap"):
        result["basket_"+horizon] = float(np.mean([result[m+"_"+horizon] for m in stocks]))
    return result, max(ends)


def datasets(stocks, crypto):
    daily, weekends = [], []
    first = max(v[1]["closes"] for v in stocks.values())
    for bar in stocks["US"]:
        cutoff = bar["closes"] + 300
        if cutoff < first:
            continue
        values = []
        for market, bars in stocks.items():
            i = bisect_right([r["closes"] for r in bars], cutoff)-1
            latest = CALENDAR.last_completed(market, datetime.fromtimestamp(cutoff, UTC))
            if i < 1 or bars[i]["date"] != latest.date.isoformat() or CALENDAR.previous(market, latest.date).date.isoformat() != bars[i-1]["date"]:
                break
            r = bars[i]
            values.append((r["close"], bars[i-1]["close"], r["high"], r["low"]))
        outcome = future_outcomes(stocks, cutoff)
        if len(values) == 4 and outcome:
            daily.append({"at": cutoff, "values": values, "targets": outcome[0], "end": outcome[1]})
    day = datetime.fromtimestamp(first, UTC).replace(hour=12, minute=0, second=0, microsecond=0)
    while day.timestamp() < stocks["US"][-1]["closes"]:
        if day.weekday() == 6:
            cutoff = day.timestamp()
            values = []
            for coin in ("BTC", "ETH"):
                bars = crypto[coin]
                i = bisect_right([r["closes"] for r in bars], cutoff)
                window = bars[max(0, i-6):i]
                if len(window) != 6 or abs(window[-1]["closes"]+0.001-cutoff) > .01 or abs(window[0]["opens"]-(cutoff-86400)) > .01:
                    break
                if any(abs(b["opens"]-a["opens"]-14400) > .01 for a,b in zip(window,window[1:])):
                    break
                values.append((window[-1]["close"], window[0]["open"], max(r["high"] for r in window), min(r["low"] for r in window)))
            outcome = future_outcomes(stocks, cutoff)
            if len(values) == 2 and outcome:
                weekends.append({"at": cutoff, "values": values, "targets": outcome[0], "end": outcome[1]})
        day += timedelta(days=1)
    return {"daily": daily, "weekend": weekends}


def split(rows):
    a, b = int(len(rows)*.6), int(len(rows)*.8)
    # Purge every sample whose five-session outcome overlaps the next partition.
    return ([r for r in rows[:a] if r["end"] < rows[a]["at"]],
            [r for r in rows[a:b] if r["end"] < rows[b]["at"]], rows[b:])


def scores(rows, params):
    return np.array([50+50*np.dot([price_signal(*v, scale=params["scale"], momentum_weight=params["momentum"]) for v in r["values"]], params["weights"]) for r in rows])


def correlation(x, y):
    if len(x) < 3 or np.std(x) == 0 or np.std(y) == 0:
        return 0.
    return float(np.corrcoef(x, y)[0, 1])


def rank_ic(x, y):
    return correlation(pd.Series(x).rank().to_numpy(), pd.Series(y).rank().to_numpy())


def interval(x, y, block):
    rng = np.random.default_rng(20261121)
    n = len(x)
    samples = []
    for _ in range(500):
        starts = rng.integers(0, n, size=math.ceil(n/block))
        idx = np.concatenate([(np.arange(block)+s) % n for s in starts])[:n]
        samples.append(rank_ic(x[idx], y[idx]))
    return np.quantile(samples, [.025,.975]).round(4).tolist()


def metrics(rows, score, block, thresholds):
    out = {}
    bins = np.digitize(score, thresholds)
    for target in rows[0]["targets"]:
        y = np.array([r["targets"][target] for r in rows])
        out[target] = {"n": len(y), "pearson": round(correlation(score,y),4), "spearman": round(rank_ic(score,y),4),
                       "ic_95_block_bootstrap": interval(score,y,block), "base_up_pct": round(float(np.mean(y>0))*100,2),
                       "buckets": [{"n": int(sum(bins==i)), "mean_return_pct": round(float(np.mean(y[bins==i])),4) if sum(bins==i) else None,
                                    "up_pct": round(float(np.mean(y[bins==i]>0))*100,2) if sum(bins==i) else None} for i in range(5)]}
    return out


def calibrate(rows, mode):
    if len(rows) < 150:
        raise ValueError(f"{mode}: fewer than 150 usable samples; no calibration")
    train, validation, test = split(rows)
    baseline = {"scale": 2. if mode == "daily" else 4., "momentum": .7,
                "weights": [.25]*4 if mode == "daily" else [2/3,1/3]}
    weights = [[.25]*4]+[[.4 if i==j else .2 for i in range(4)] for j in range(4)] if mode == "daily" else [[w,1-w] for w in (.5,2/3,.8)]
    grid = [{"scale": s,"momentum": m,"weights": w} for s in ((1.,2.,4.) if mode=="daily" else (2.,4.,8.)) for m in (.5,.7,1.) for w in weights]
    target = lambda part: np.array([r["targets"]["basket_1d"] for r in part])
    ranked = sorted(grid, key=lambda p: rank_ic(scores(train,p),target(train)), reverse=True)
    chosen = max(ranked[:3], key=lambda p: rank_ic(scores(validation,p),target(validation)))
    boundaries = np.quantile(scores(train,chosen), [.2,.4,.6,.8]).round(2).tolist()
    block = 10 if mode=="daily" else 4
    baseline_metrics = metrics(test,scores(test,baseline),block,[20,40,60,80])
    candidate_metrics = metrics(test,scores(test,chosen),block,boundaries)
    # No automatic promotion: this reconstruction omits news, live proxies and intraday snapshots.
    return {"n":len(rows), "partitions": {name:{"n":len(part),"start":datetime.fromtimestamp(part[0]["at"],UTC).isoformat(),"end":datetime.fromtimestamp(part[-1]["at"],UTC).isoformat()}
            for name,part in (("train",train),("validation",validation),("test",test))},
            "candidate_count":len(grid), "baseline":baseline, "candidate":chosen,
            "candidate_train_ic":round(rank_ic(scores(train,chosen),target(train)),4),
            "candidate_validation_ic":round(rank_ic(scores(validation,chosen),target(validation)),4),
            "candidate_quantile_thresholds":boundaries, "baseline_test":baseline_metrics, "candidate_test":candidate_metrics,
            "decision":"保留线上固定参数；候选仅作价格子模型研究，不替代完整情绪算法"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    cache=args.output/"raw";cache.mkdir(exist_ok=True)
    now=datetime.now(UTC)
    with ThreadPoolExecutor(4) as pool:
        history=dict(zip(SYMBOLS,pool.map(lambda m:stock_history(m,cache,now),SYMBOLS)))
    stocks={m:v[0] for m,v in history.items()}
    start=datetime.fromtimestamp(max(v[1]["closes"] for v in stocks.values()),UTC)-timedelta(days=2)
    end=datetime.fromtimestamp(stocks["US"][-1]["closes"],UTC)
    # Stable UTC day bounds make the cache reusable on repeated checks.
    start=start.replace(hour=0,minute=0,second=0,microsecond=0)
    end=end.replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)
    print("Stock histories:", {m:len(v) for m,v in stocks.items()},flush=True)
    with ThreadPoolExecutor(2) as pool:
        crypto=dict(zip(("BTC","ETH"),pool.map(lambda c:crypto_history(c,start,end,cache),("BTC","ETH"))))
    print("Crypto histories:",{c:len(v) for c,v in crypto.items()},flush=True)
    samples=datasets(stocks,crypto)
    report={"generated_at":now.isoformat(),"sources":{m:{"source":history[m][1],"bars":len(v),"first":v[0]["date"],"last":v[-1]["date"]} for m,v in stocks.items()},"results":{}}
    for mode,rows in samples.items():
        print("Calibrating",mode,len(rows),flush=True)
        report["results"][mode]=calibrate(rows,mode)
        with (args.output/(mode+"-samples.csv")).open("w",encoding="utf-8-sig",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=["cutoff_utc","outcome_end_utc","baseline_score","candidate_score",*rows[0]["targets"]])
            writer.writeheader()
            base=scores(rows,report["results"][mode]["baseline"]);candidate=scores(rows,report["results"][mode]["candidate"])
            for r,b,c in zip(rows,base,candidate):
                writer.writerow({"cutoff_utc":datetime.fromtimestamp(r["at"],UTC).isoformat(),"outcome_end_utc":datetime.fromtimestamp(r["end"],UTC).isoformat(),"baseline_score":round(b,4),"candidate_score":round(c,4),**r["targets"]})
    (args.output/"results.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    write_report(report,args.output)
    print("Saved",args.output/"results.json",flush=True)


def write_report(report, output):
    research_date = datetime.fromisoformat(report['generated_at']).astimezone(ZoneInfo('Asia/Shanghai')).date()
    last_date = min(row['last'] for row in report['sources'].values())
    lines = ["# STock 情绪指标历史回测与校准", "", f"研究日期：{research_date}。价格数据截至 {last_date}。", "",
        "## 结论", "", "本轮没有证明分数越高、后续股票收益越高。日常价格分在最终检验集呈弱反向关系；周末加密分的置信区间跨越零。候选参数没有提供可靠改善，因此保留线上权重与 20/40/60/80 阈值，不把当前分数当成上涨概率。", "",
        "完成的是价格子模型的历史重建检验，不是完整线上情绪指标的回测：新闻/社交原始历史、盘中快照和纳指 CFD 历史均未纳入。不能据此把新闻 40% 权重称为已经校准。", "",
        "## 数据与时点", "", "| 市场 | 来源 | 历史起止 | 有效日线 |", "| --- | --- | --- | --- |"]
    for market,row in report['sources'].items():
        lines.append(f"| {MARKETS[market]['name']} | {row['source']} | {row['first']} 至 {row['last']} | {row['bars']} |")
    lines += ["", "- 日常样本：每个美股交易日收盘后 5 分钟，取当时四地最近已完成交易日的价格和高低区间。遇到缺失交易日就剔除，不补造价格。", 
        "- 周末样本：每周日 UTC 12:00（北京时间 20:00），使用此前完整 24 小时的 Binance BTC/USDT、ETH/USDT 四小时 K 线。其结果仅代表加密分，未混入今天搜索到的旧新闻。",
        "- 主要目标：信号之后各市场下一次真实开盘，到该市场第 1 / 第 5 个交易日收盘的收益；四市场简单等权，不含汇率、分红和交易费用。另报下一次开盘相对前收的缺口，仅作解释，不代表可在旧收盘价成交。",
        "- 时间顺序按 60% / 20% / 20% 分为训练、验证、最终检验集。剔除结果窗口跨入下一分区的样本。先在训练集筛选前三组，再按验证集择优，最终检验集不参与选择。",
        "- IC 是情绪分数与后续收益的 Spearman 等级相关系数，不是预测准确率。95% 区间使用 500 次时间块自助抽样（日常 10 个样本一块、周末 4 个），随机种子固定；这是探索性区间，未作跨市场/多期限显著性校正。", ""]
    for mode,title in [('daily','日常价格分'),('weekend','周末加密分')]:
        data=report['results'][mode]
        lines += [f"## {title}","", f"有效样本 {data['n']} 个；候选参数组合 {data['candidate_count']} 组。", "",
            "| 分区 | 样本数 | UTC 起止 |", "| --- | --- | --- |"]
        for key,name in [('train','训练'),('validation','验证'),('test','最终检验')]:
            row=data['partitions'][key];lines.append(f"| {name} | {row['n']} | {row['start'][:10]} 至 {row['end'][:10]} |")
        lines += ["", "| 最终检验目标 | 现有参数 IC | 95% 区间 | 候选参数 IC | 95% 区间 |", "| --- | --- | --- | --- | --- |"]
        for key,name in [('basket_1d','四市场次日盘中'),('basket_5d','四市场未来 5 日'),('basket_gap','四市场下次开盘缺口')]:
            a=data['baseline_test'][key];b=data['candidate_test'][key]
            lines.append(f"| {name} | {a['spearman']:+.4f} | {a['ic_95_block_bootstrap']} | {b['spearman']:+.4f} | {b['ic_95_block_bootstrap']} |")
        chosen=data['candidate'];names=['A股','港股','美股','韩股'] if mode=='daily' else ['BTC','ETH']
        lines += ["", "候选权重："+'、'.join(f"{n} {w*100:.0f}%" for n,w in zip(names,chosen['weights']))+f"；动量占比 {chosen['momentum']*100:.0f}%，tanh 涨跌幅尺度 {chosen['scale']:.0f}%。",
            f"候选分数的训练集五等分阈值：{data['candidate_quantile_thresholds']}。这些只是样本分位数，不是盈利概率或建议交易线；未替换线上语义阈值。", "",
            "| 现有分档 | 最终样本数 | 次日盘中平均收益 | 上涨比例 |", "| --- | --- | --- | --- |"]
        for label,b in zip(['0–20','20–40','40–60','60–80','80–100'],data['baseline_test']['basket_1d']['buckets']):
            lines.append(f"| {label} | {b['n']} | {b['mean_return_pct']}% | {b['up_pct']}% |")
        lines += ["", "| 市场 | 现有分数与次日收益 IC | 95% 区间 |", "| --- | --- | --- |"]
        for market in SYMBOLS:
            b=data['baseline_test'][market+'_1d'];lines.append(f"| {MARKETS[market]['name']} | {b['spearman']:+.4f} | {b['ic_95_block_bootstrap']} |")
        lines += [""]
    lines += ["## 新闻、社交和继续检验", "",
        "本地社交库有 4,432 条公开社区记录，采集跨度为 2026-11-04 至 2026-11-19，来自 Hacker News、Trading Q&A、ValuePickr；生产站公开社区记录从 11 月 18 日开始。小红书、抖音、X、Threads、Reddit、Instagram 尚无授权采集数据。这不足以校准上述六个平台的权重，更不能用其他社区替代它们宣称验证。",
        "本地新闻库虽有约 7 万条记录，但不能用当前最新解读覆盖过去时点，也不能按旧发布时间倒填新采集内容。此轮未用这些记录调参。新增情绪留档保留真实观察时间、原始新闻版本、价格输入、公式输出：工作台启用期间最多每 5 分钟记录一次，重启不覆盖旧版本。缺口仍保留为缺口。",
        "休市新闻采样扩为 CNBC、中新网财经、BBC Business、BBC World、Google News 中文宏观、Google News 全球宏观六路。逐路标明可用状态；仍去重并最多选 5 条重要事件，不以来源数增加而放大同一新闻的影响。社交平台授权入口与公开新闻分开标识。", "",
        "## 复现与限制", "",
        "运行：`python scripts/backtest_market_mood.py --output artifacts/mood-backtest-20261121`。同目录包含 `results.json`、`daily-samples.csv`、`weekend-samples.csv`、`raw/` 原始响应（来源 URL 与抓取时间）。再次使用该目录会复用本次缓存。",
        "数据是今天获取的历史日线，可能存在供应商修订；没有真实历史盘中可得性证明。四市场开收盘时间不同，等权目标不是可直接交易的同步组合。周末最终检验只有 52 个样本，极端分档尤其稀少。反向相关也不能直接据此倒转评分；那需要新的、未参与发现的检验数据。", ""]
    (output/'情绪指标回测报告.md').write_text('\n'.join(lines),encoding='utf-8')


if __name__ == "__main__":
    main()
