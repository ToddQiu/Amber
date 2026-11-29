"""Freeze the workbench's public sentiment readings when a report is requested."""
from copy import deepcopy
from datetime import datetime
import math
from zoneinfo import ZoneInfo


def _stamp(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if moment.tzinfo is not None:
            return moment.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        pass
    return "未知"


def _score(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 100


def capture(provider, requested_at):
    try:
        mood = deepcopy(provider()) if provider else {}
    except Exception:
        mood = {}
    daily = mood.pop("daily_sentiment", None) or {}
    cnn = daily.get("cnn") or {}
    value = mood.get("score")
    name = "休市情绪" if mood.get("mode") == "offhours" else "综合市场情绪"
    sources = [f"{row.get('name') or row.get('symbol')}：{_stamp(row.get('quote_time'))}"
               for row in mood.get("components") or [] if row.get("weight", 0) > 0]
    blend = mood.get("cnn_blend") or {}
    weight = blend.get("cnn_weight", 0)
    method = (f"CNN 权重 {weight:g}%，其七个分项不重复计权；试运行权重尚未获得预测有效性验证。"
              if weight else "本次 CNN 未参与顶部评分。")
    details = [f"评分计算时间：{_stamp(mood.get('as_of'))}。", "数据时间：" + "；".join(sources) + "。" if sources else "数据时间：暂无有效输入。", method]
    if mood.get("refreshing"):
        details.append("采集正在更新；本期保存请求时已有的有效读数。")
    cnn_value = cnn.get("score")
    rating = cnn.get("rating") or "未分类"
    cnn_details = f"数据时间：{_stamp(cnn.get('source_time'))}；采集时间：{_stamp(cnn.get('captured_at'))}。日频指标。"
    if cnn.get("stale"):
        cnn_details += "数据已过期，仅保留历史参考值。"
    elif daily.get("error"):
        cnn_details += "最新采集未成功，保留上次读数。"
    return {
        "title": "生成时情绪快照", "captured_at": requested_at.isoformat(),
        "summary": f"报告请求时锁定：{_stamp(requested_at.isoformat())}（北京时间）；以下数据时间均为北京时间，后续导出保留本期读数。",
        "market_mood": mood, "cnn": cnn,
        "rows": [
            {"title": f"顶部{name} · {value:.1f} / 100 · {mood.get('label') or '待判断'}" if _score(value) else f"顶部{name} · 数据不足",
             "detail": " ".join(details), "source": "STock 综合情绪算法", "as_of": mood.get("as_of")},
            {"title": f"CNN 恐惧与贪婪指数 · {cnn_value:.2f} / 100 · {rating}" if _score(cnn_value) else "CNN 恐惧与贪婪指数 · 暂无数据",
             "detail": cnn_details, "source": "CNN Markets", "as_of": cnn.get("source_time"), "url": cnn.get("source_url")},
        ],
    }
