"""User-selected CNN 20% trial; seven sub-indicators are explanatory only."""
import copy
from datetime import datetime, timedelta, timezone
import math

CNN_WEIGHT = .2
DAILY_THRESHOLDS = (41.0, 49.58, 55.6, 64.6)
OFFHOURS_THRESHOLDS = (20, 40, 60, 80)
LABELS = ("明显偏空", "偏空", "中性", "偏多", "明显偏多")
METHOD = (
    "CNN20%试运行：总分=现有情绪×80%+CNN恐惧与贪婪×20%。CNN总分只计一次，七分项不另加权。"
    "20%由用户指定，未获正向预测验证。2026-11-22历史重建：日常223个、周末49个样本；"
    "独立检验段次日IC：日常原分−0.0547、融合−0.1294；周末加密原分−0.0909、融合−0.2848。"
    "日常分档用训练段20/40/60/80分位41/49.58/55.6/64.6；休市样本不足，保留20/40/60/80。"
    "历史新闻、社交、盘中CFD未齐，不能视为完整模型验证。CNN缺失、时间无效或超过4天时恢复原模型；"
    "分数表示情绪强弱，不是上涨概率。"
)


def _valid_score(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 100


def combine(result, daily, now=None):
    now = now or datetime.now(timezone.utc)
    result = copy.deepcopy(result)
    cnn = (daily or {}).get('cnn') or {}
    usable = False
    status = '日频数据缺失'
    try:
        source = datetime.fromisoformat(cnn['source_time'].replace('Z', '+00:00'))
        captured = datetime.fromisoformat(cnn['captured_at'].replace('Z', '+00:00'))
        if source.tzinfo is None or captured.tzinfo is None or source > now or captured > now or source > captured:
            status = '来源或采集时间无效'
        elif now-source > timedelta(days=4):
            status = '日频数据过期'
        elif _valid_score(cnn.get('score')):
            usable = True
            status = '日频 · 上次采集' if (daily or {}).get('error') else '日频参考'
    except (KeyError, ValueError, TypeError, AttributeError):
        pass
    base = result.get('score')
    applied = usable and _valid_score(base)
    thresholds = OFFHOURS_THRESHOLDS if result.get('mode') == 'offhours' else DAILY_THRESHOLDS
    if applied:
        result['score'] = round((1-CNN_WEIGHT)*base + CNN_WEIGHT*cnn['score'], 1)
        result['label'] = LABELS[sum(result['score'] >= threshold for threshold in thresholds)]
        for row in result.get('components', []):
            row['weight'] = round(row.get('weight', 0)*(1-CNN_WEIGHT), 2)
    result.setdefault('components', []).append({
        'market_name':'CNN', 'name':'恐惧与贪婪指数', 'symbol':'F&G', 'source':'CNN Markets',
        'quote_time':cnn.get('source_time'), 'score':cnn.get('score') if usable else None,
        'weight':CNN_WEIGHT*100 if applied else 0,
        'status':status if _valid_score(base) else '原情绪数据不足，CNN不单独补分',
        'factors':'总分计入一次；七分项仅作解释'})
    result['coverage'] = result.get('coverage',0) + int(usable)
    result['total'] = result.get('total',4) + 1
    result['cnn_blend'] = {'status':'trial' if applied else 'base_missing' if not _valid_score(base) else 'unavailable',
                           'base_score':base, 'cnn_weight':20 if applied else 0,
                           'thresholds':list(thresholds) if applied else list(OFFHOURS_THRESHOLDS),
                           'predictive_validation':False, 'research_date':'2026-11-22',
                           'daily_samples':223, 'weekend_samples':49}
    result['version'] = 3
    result['method'] = METHOD + '\n原模型：' + result.get('method','')
    return result
