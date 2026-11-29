"""CNN daily reconstruction; fixed time split, no test-driven parameter selection."""
import argparse
from bisect import bisect_right
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

import numpy as np

from backtest_market_mood import split, rank_ic, interval

UTC = timezone.utc
WEIGHTS = (0, .1, .2, .3, .4)


def cnn_history(payload):
    result = {}
    for row in sorted(payload['fear_and_greed_historical']['data'], key=lambda r:r['x']):
        value = row['y']
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value) or not 0 <= value <= 100:
            raise ValueError('Invalid historical CNN score')
        day = datetime.fromtimestamp(row['x']/1000, UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        # Date labels are not publication times: defer the entire daily value to the next UTC day.
        # CNN appends a live reading to the dated history; keep the last observation of that day.
        result[day] = {'date': day.date().isoformat(), 'available': (day+timedelta(days=1)).timestamp(), 'score':value}
    return [result[day] for day in sorted(result)]


def align(samples, history):
    times = [r['available'] for r in history]
    rows = []
    for row in samples:
        at = datetime.fromisoformat(row['cutoff_utc']).timestamp()
        index = bisect_right(times, at)-1
        if index < 0 or at-(times[index]-86400) > 4*86400:
            continue
        rows.append({'at':at, 'end':datetime.fromisoformat(row['outcome_end_utc']).timestamp(),
                     'base':float(row['baseline_score']), 'cnn':history[index]['score'],
                     'cnn_date':history[index]['date'], 'cnn_available':history[index]['available'],
                     'targets':{k:float(row[k]) for k in ('basket_1d','basket_5d','US_1d')}})
    if any(b['at'] <= a['at'] for a,b in zip(rows, rows[1:])):
        raise ValueError('Samples must be chronological')
    return rows


def scores(rows, weight):
    return np.array([round((1-weight)*round(r['base'],1)+weight*r['cnn'],1) for r in rows])


def delta_interval(baseline, candidate, y, block):
    rng = np.random.default_rng(20261122)
    values = []
    for _ in range(500):
        starts = rng.integers(0,len(y),size=int(np.ceil(len(y)/block)))
        indices = np.concatenate([(np.arange(block)+s)%len(y) for s in starts])[:len(y)]
        values.append(rank_ic(candidate[indices],y[indices])-rank_ic(baseline[indices],y[indices]))
    return np.quantile(values,[.025,.975]).round(4).tolist()


def evaluate(rows, weight, boundaries, block):
    x = scores(rows,weight); baseline = scores(rows,0)
    bins = np.digitize(x,boundaries)
    result = {}
    for target in ('basket_1d','basket_5d','US_1d'):
        y=np.array([r['targets'][target] for r in rows])
        result[target]={'ic':round(rank_ic(x,y),4),'ic_95':interval(x,y,block),
                        'delta_ic_95':delta_interval(baseline,x,y,block),
                        'buckets':[{'n':int(sum(bins==i)),
                                    'mean_return_pct':round(float(np.mean(y[bins==i])),4) if sum(bins==i) else None,
                                    'up_pct':round(float(np.mean(y[bins==i]>0))*100,2) if sum(bins==i) else None} for i in range(5)]}
    return result


def calibrate(rows, mode):
    if len(rows)<40:
        raise ValueError('Insufficient even for a descriptive holdout check')
    train, validation, test = split(rows)
    target = lambda part:np.array([r['targets']['basket_1d'] for r in part])
    evidence = [{'weight':w, 'train_ic':round(rank_ic(scores(train,w),target(train)),4),
                 'validation_ic':round(rank_ic(scores(validation,w),target(validation)),4)} for w in WEIGHTS]
    enough = len(train)>=100 and len(validation)>=30 and len(test)>=30
    selected = None
    if enough:
        shortlist = sorted(evidence,key=lambda r:r['train_ic'],reverse=True)[:3]
        shortlist += [evidence[0]] if evidence[0] not in shortlist else []
        selected = max(shortlist,key=lambda r:(r['validation_ic'],-r['weight']))['weight']
    requested = .2  # Explicit user choice, not selected after examining the holdout.
    boundaries = np.quantile(scores(train,requested),[.2,.4,.6,.8]).round(2).tolist() if enough else [20,40,60,80]
    block = 10 if mode=='daily' else 4
    result = {'n':len(rows), 'calibration_eligible':enough,
              'partitions':{k:{'n':len(part),'start':datetime.fromtimestamp(part[0]['at'],UTC).isoformat(),
                              'end':datetime.fromtimestamp(part[-1]['at'],UTC).isoformat()}
                            for k,part in [('train',train),('validation',validation),('test',test)]},
              'weight_grid':evidence, 'candidate_weight':selected, 'requested_weight':requested,
              'thresholds':boundaries, 'threshold_method':'训练集20/40/60/80分位' if enough else '样本不足，保留20/40/60/80',
              'train_factor_correlation':round(rank_ic(scores(train,0),np.array([r['cnn'] for r in train])),4),
              'baseline_test':evaluate(test,0,[20,40,60,80],block),
              'requested_test':evaluate(test,requested,boundaries,block)}
    if selected is not None:
        result['candidate_test']=evaluate(test,selected,np.quantile(scores(train,selected),[.2,.4,.6,.8]),block)
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--price-dir',type=Path,required=True)
    parser.add_argument('--cnn-file',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    history=cnn_history(json.loads(args.cnn_file.read_text(encoding='utf-8')))
    inputs=[args.cnn_file,*[args.price_dir/(m+'-samples.csv') for m in ('daily','weekend')]]
    report={'generated_at':datetime.now(UTC).isoformat(),'cnn_url':'https://edition.cnn.com/markets/fear-and-greed',
            'cnn_days':len(history),'cnn_start':history[0]['date'],'cnn_end':history[-1]['date'],
            'inputs':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs},'results':{}}
    for mode in ('daily','weekend'):
        with (args.price_dir/(mode+'-samples.csv')).open(encoding='utf-8-sig',newline='') as file:
            rows=align(list(csv.DictReader(file)),history)
        print(mode,len(rows),flush=True)
        report['results'][mode]=calibrate(rows,mode)
        with (args.output/(mode+'-aligned.csv')).open('w',encoding='utf-8-sig',newline='') as file:
            writer=csv.DictWriter(file,fieldnames=['cutoff_utc','cnn_date','cnn_available_utc','base','cnn','trial20','outcome_end_utc','basket_1d','basket_5d','US_1d'])
            writer.writeheader()
            for row in rows:
                writer.writerow({'cutoff_utc':datetime.fromtimestamp(row['at'],UTC).isoformat(),'cnn_date':row['cnn_date'],
                                 'cnn_available_utc':datetime.fromtimestamp(row['cnn_available'],UTC).isoformat(),
                                 'base':round(row['base'],1),'cnn':row['cnn'],'trial20':float(scores([row],.2)[0]),
                                 'outcome_end_utc':datetime.fromtimestamp(row['end'],UTC).isoformat(),**row['targets']})
    (args.output/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    params={'version':3,'cnn_weight':.2,'status':'user_selected_trial','predictive_validation':False,
            'daily_thresholds':report['results']['daily']['thresholds'],'offhours_thresholds':[20,40,60,80],
            'research_date':'2026-11-22','sample_counts':{m:r['n'] for m,r in report['results'].items()},
            'test_ic':{m:{'baseline':r['baseline_test']['basket_1d']['ic'],'cnn20':r['requested_test']['basket_1d']['ic']} for m,r in report['results'].items()}}
    (args.output/'parameters.json').write_text(json.dumps(params,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=['# CNN 与 STock 顶部情绪：历史检验及20%试运行','',
           'CNN权重20%由用户指定，现有情绪保留80%；它不是回测择优或证明有效的权重。CNN总分仅计入一次，七分项不额外叠加。',
           'CNN与价格信号仍可能相关，不声称两者独立。指数分数描述风险情绪，不是随后上涨概率。','',
           '## 数据与隔离','',f"CNN历史区间：{history[0]['date']} 至 {history[-1]['date']}，{len(history)}条。",
           '四市场及加密价格复用2026-11-21已留存的公开来源响应及样本；输入文件SHA-256记录在results.json。',
           'CNN为当前获取的历史序列，不是当时逐日留存版本，可能被供应商修订。历史x日期不等于发布时间；保守地在该UTC日期结束后才允许使用该值，超过4天不用。此时间假设仍无法证明历史盘中可得性。',
           '日常信号时点为每次美股收盘后5分钟；周末为周日UTC12:00。沿用已有固定价格公式；目标从信号之后下一次真实开盘起算1日/5日收益，四市场简单等权，不含汇率、分红及费用，不是可成交的策略收益。',
           '60%/20%/20%按时间分训练、验证、最终检验，并剔除5日结果跨入下一分区的样本。候选CNN权重仅0/10/20/30/40%；先按训练IC取前三及0基线，再按验证IC选择，最终段不参与选择。',
           '日常试运行分档采用20%模型的训练集20/40/60/80分位，仅校准情绪分布。休市样本不足，保留原分档，不能宣称新闻/社交权重已校准。',
           '95%区间为500次时间块自助抽样（日常块10、周末块4）；属于探索性检验，未作多重检验校正。','']
    for mode,title in [('daily','日常价格＋CNN'),('weekend','周末加密＋CNN')]:
        r=report['results'][mode]
        lines += ['## '+title,'',f"有效样本 {r['n']}；分区 {[(k,v['n']) for k,v in r['partitions'].items()]}。",
                  f"统计候选权重：{'未选择' if r['candidate_weight'] is None else str(round(r['candidate_weight']*100))+'%'}；{'样本不足，不选参数。' if not r['calibration_eligible'] else '只按训练/验证段选择。'}",
                  f"训练段因子等级相关：{r['train_factor_correlation']}。试运行阈值：{r['thresholds']}（{r['threshold_method']}）。",'',
                  '| 最终检验目标 | 原分数IC | CNN20% IC | CNN20% IC的95%区间 | 相对原分数IC改善的95%区间 |',
                  '| --- | --- | --- | --- | --- |']
        for target,name in [('basket_1d','四市场次日'),('basket_5d','四市场5日'),('US_1d','美股次日')]:
            base=r['baseline_test'][target];trial=r['requested_test'][target]
            lines.append(f"| {name} | {base['ic']} | {trial['ic']} | {trial['ic_95']} | {trial['delta_ic_95']} |")
        lines += ['', '| 20%模型分档 | 样本数 | 次日平均收益 | 上涨比例 |','| --- | --- | --- | --- |']
        for label,b in zip(['明显偏空','偏空','中性','偏多','明显偏多'],r['requested_test']['basket_1d']['buckets']):
            mean='—' if b['mean_return_pct'] is None else str(b['mean_return_pct'])+'%'
            up='—' if b['up_pct'] is None else str(b['up_pct'])+'%'
            lines.append(f"| {label} | {b['n']} | {mean} | {up} |")
        lines += ['']
    lines += ['## 结论与限制','',
              '本轮未验证CNN加入后具有稳定的正向预测增益，不自动上线统计择优候选；按用户决定使用20%参考权重试运行。',
              '日常原价格子分存在反向关系；不在看到检验结果后倒转分数或更换目标来追求漂亮结果。周末新闻/社交的真实历史版本、历史盘中CFD不齐，周末检验仅覆盖BTC/ETH代理，不能代表完整线上休市模型。',
              '线上CNN显示实际来源与采集时间，缺失/超过4天/未来时间时剔除并恢复原模型；CNN不用于填补本来无有效总分的行情。实际融合输出继续按真实观察时点留档，供未来前向检验。','']
    (args.output/'CNN情绪回测与校准报告.md').write_text('\n'.join(lines),encoding='utf-8')
    print(json.dumps(params,ensure_ascii=False),flush=True)


if __name__=='__main__': main()
