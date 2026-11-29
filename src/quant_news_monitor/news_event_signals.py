"""Issuer-level financial events in the original reporting language."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from .models import NewsItem, iso_utc
from .stock_mentions import AMBIGUOUS_TICKERS, SOCIAL_COMPANY_NAMES


@dataclass(frozen=True)
class EventRule:
    event: str
    area: str
    reason: str
    # Directional exposure, economic importance and confidence in the reported fact.
    exposure: float
    importance: float
    confidence: float
    expression: str


METRIC = r'(?:归母净利润|扣非净利润|净利润|净利|盈利|营业利润|利润|营业额|营收|营业收入|销售额|毛利率|自由现金流|net income|operating income|earnings(?: per share)?|(?:net |operating )?profits?|(?:net )?sales|revenues?|turnover|(?:gross|operating|net) margin|free cash flow|(?:diluted )?eps\b)'
COST = r'(?:生产成本|营业成本|投入成本|采购成本|原材料成本|input costs?|production costs?|procurement costs?)'
RISE = r'(?:增长|增加|上升|上涨|提升|攀升|上扬|翻倍|翻番|倍增|rises?|rose|grew|grown|grows?|increas(?:es|ed)|expand(?:s|ed)?|surge[sd]?|(?:doubl|tripl)(?:es?|ed))(?![a-z])'
FALL = r'(?:下降|减少|下滑|下跌|降低|萎缩|回落|falls?|fell|declin(?:es|ed)|drop(?:s|ped)|shrank|shrink(?:s)?|decreas(?:es|ed))(?![a-z])'
PERIOD = r'(?:(?:较|比)(?:上年|去年|上季|上月|上周|前期)(?:同期|季度|度)?|同比|环比|报告期内|去年同期相比|year.on.year|quarter.on.quarter)'
MOD = rf'\s*(?:{PERIOD}\s*)?(?:(?:大幅|显著|持续|进一步|实际|已经|has|have|was|were)\s*)?'
RAISE = r'(?:提高|上调|调高|上修|调升|raise[sd]?|lift(?:s|ed)?|increase[sd]?|hike[sd]?|boost(?:s|ed)?)'
CUT = r'(?:调低|下调|下修|调降|削减|调减|cut(?:s)?|lower(?:s|ed)?|slash(?:es|ed)?|trim(?:s|med)?|reduce[sd]?)'
GUIDANCE = r'(?:指引|展望|预期|预测|guidance|outlook|forecast)'
FORECAST_MOD = r'(?:\s*(?:its|the|group|quarterly|full.year|annual|revenue|earnings|sales|profit|eps|全年|年度|下季度|季度|营收|营业收入|净利润|盈利|业绩|销量)\s*){0,5}'
PAYOUT = r'(?:每股)?(?:红利|股息|分红|dividends?)'
CONTRACT = r'(?:订单|(?!的)[\u4e00-\u9fff]{0,8}(?:供货|采购|销售|销售服务)合同|供货协议)'
RELATED_PARTY_RESULT = re.compile(
    rf'\b(?:customer|supplier|competitor|rival)(?:[’\x27]s\s+|\s+(?:reported|posts?|posted)\s+)(?:record |quarterly )?{METRIC}'
    rf'|(?:竞争对手|供应商|客户)(?:的|披露)?(?:季度|全年)?{METRIC}', re.I)
NUMBER = r'(?:\s*(?:by\s+)?(?P<pct>\d+(?:\.\d+)?)\s*(?:[%％]|percent\b))?'
RECORD = r'(?:创(?:下)?(?:历史|纪录|记录)?新高|创(?:下)?(?:历史)?(?:纪录|记录)|刷新(?:历史)?纪录|(?:hit|hits|reached|set|sets) (?:a |an )?(?:new |all.time )?record(?: high)?)'
# @ is the selected issuer, replaced after resolving its aliases. Role-sensitive
# expressions distinguish the supplier from a buyer or the object of a lawsuit.
RULES = (
    EventRule('earnings', '业绩超过预期', '报道明确比较了经营数据与预期，超出预期的幅度须由实际值和预期值核对。', .95, .89, .83,
              rf'{METRIC}\s*(?:显著|大幅)?(?:超出预期|超预期|高于预期|(?:beats?|above|exceed(?:s|ed)?) (?:consensus |analyst )?(?:estimates|expectations))'),
    EventRule('earnings', '业绩低于预期', '报道明确指出经营数据低于预期，落差幅度须由实际值和预期值核对。', -.95, .89, .83,
              rf'{METRIC}\s*(?:显著|大幅)?(?:不及预期|低于预期|(?:miss(?:es|ed)?|below) (?:consensus |analyst )?(?:estimates|expectations))' + NUMBER),
    EventRule('earnings', '由亏转盈', '本期从亏损转为盈利，经营结果改善。', .93, .89, .82,
              r'扭亏为盈|转亏为盈|由亏转盈|\b(?:swings?|swung|returns?|returned) to (?:a )?(?:net )?profit'),
    EventRule('earnings', '由盈转亏', '本期从盈利转为亏损，经营结果恶化。', -.93, .89, .82,
              r'由盈转亏|转盈为亏|\b(?:swings?|swung|turns?|turned) (?:from (?:a )?profit )?to (?:a )?(?:net )?loss|(?:reversing|compared (?:with|to)) (?:a )?(?:year.earlier|prior.year) profit'),
    EventRule('guidance', '业绩指引上调', '公司提高了经营指引，实际兑现程度要在后续业绩中核对。', .85, .80, .78,
              RAISE + FORECAST_MOD + GUIDANCE + '|' + GUIDANCE + MOD + RAISE),
    EventRule('guidance', '业绩指引下调', '公司下调了经营指引，表明管理层对未来经营的预期转弱。', -.85, .80, .78,
              CUT + FORECAST_MOD + GUIDANCE + '|' + GUIDANCE + MOD + CUT),
    EventRule('earnings', '已披露经营业绩', '报道指出经营指标创出纪录，提供了已实现业绩的方向证据。', .95, .88, .85,
              rf'{METRIC}{MOD}{RECORD}|\brecord(?:.high)? (?:quarterly |annual )?{METRIC}\b'),
    EventRule('earnings', '经营指标增长', '公司披露的经营指标上升，支持本期经营改善。', .77, .71, .78, METRIC + MOD + RISE + NUMBER),
    EventRule('earnings', '经营指标下降', '公司披露的经营指标下降，对本期经营构成压力。', -.77, .71, .78, METRIC + MOD + FALL + NUMBER),
    EventRule('earnings', '经营成本上升', '投入成本上升带来利润率压力，实际影响取决于向客户转嫁成本的程度。', -.62, .62, .70,
              COST + MOD + '(?:' + RISE + '|' + RECORD + ')' + NUMBER),
    EventRule('earnings', '经营成本下降', '成本下降有助于改善经营利润率。', .62, .62, .70, COST + MOD + FALL + NUMBER),
    EventRule('capital_action', '已兑现股东回报', '报道指向已兑现或上调的股东现金回报。', .75, .64, .78,
              PAYOUT + MOD + '(?:超额兑现|' + RAISE + ')|' + RAISE + r'\s*(?:its |the )?(?:annual |quarterly |cash |现金)?' + PAYOUT),
    EventRule('capital_action', '股东回报削减', '削减或暂停派息降低了股东可获得的现金回报。', -.76, .68, .78,
              PAYOUT + MOD + CUT + '|(?:' + CUT + r'|暂停|取消|suspends?|suspended|cancels?)\s*(?:its |the )?(?:annual |regular |quarterly |cash |现金)?' + PAYOUT),
    EventRule('capital_action', '内部人减持', '报道明确披露内部人出售股票，属于持股变动，经营影响仍待观察。', -.43, .52, .74,
              r'@(?:[’\x27]s)?\s+(?:insiders?|executives?|ceo|cfo)\s+(?:sell|sells|sold|have sold)\b|@(?:的)?(?:内部人|高管)(?:披露|宣布|已)?减持'),
    EventRule('capital_action', '内部人增持', '报道明确披露内部人买入股票，属于持股变动。', .43, .52, .74,
              r'@(?:[’\x27]s)?\s+(?:insiders?|executives?|ceo|cfo)\s+(?:buy|buys|bought|have bought)\b|@(?:的)?(?:内部人|高管)(?:披露|宣布|已)?增持'),
    EventRule('order', '已获订单', '报道确认取得订单或供货合同，后续收入仍取决于履约。', .86, .78, .82,
              r'(?:签订|签下|签署|取得|获得|拿下)(?:了)?(?:大额|重大|长期|新)?' + CONTRACT + r'|\b(?:signs?|signed|secures?|secured|wins?|won|lands?) (?:a |an |the )?(?:new |binding |supply |long.term |multi.year |\$[\d,.]+ ?(?:million |billion )?)*(?:contract|order)\b'),
    EventRule('order', '订单流失', '已披露的订单取消或流失削弱了未来交付的依据。', -.86, .78, .82,
              r'(?:订单(?:被|遭)?取消|失去(?:主要|重要)?客户订单|客户(?:宣布)?(?:取消|终止)(?:已经|原先|已)?(?:签署的)?(?:供货|采购)?(?:订单|合同))|\b(?:loses?|lost) (?:a |the )?(?:signed |key |major |supply |customer |\$[\d,.]+ ?(?:million |billion )?)*(?:order|contract)\b|\b(?:customer|buyer)\s+(?:has |had )?(?:cancel(?:s|led|ed)?|terminat(?:es|ed)) (?:its |the |a |previously |agreed |signed |supply |chip )*(?:contract|orders?)\b'),
    EventRule('order', '拟供货', '报道将公司列为拟供货方，项目总投资与该公司的订单收入须分别核实。', .50, .57, .62,
              r'@(?:\s*\([^)]{0,30}\))?\s+(?:is set to|is slated to|plans to) supply\b|@(?:拟|计划)向.{1,30}(?:供货|供应)'),
    EventRule('product', '产品采用', '产品被列入客户车型或设备配置，销量和收入贡献尚待披露。', .63, .58, .73,
              r'(?:全系标配|全系搭载|官宣搭载|配备|首次搭载|首搭)\s*@(?:的)?(?:电池|芯片|平台|系统|模组)|\b(?:selects|adopts)\s+@[’\x27]s\s+(?:chips?|batteries|processors?)\b'),
    EventRule('order', '采购议价受阻', '供应商已拒绝公司的降价要求，采购成本改善面临阻力。', -.51, .55, .66,
              r'\b(?:refuses?|rejects?|rejected)\s+@[’\x27]s (?:request|demand) for (?:lower pric(?:es|ing)|price cuts?)|@[’\x27]s (?:\w+[ -]){0,3}suppliers? (?:reject|refuse)(?:d)? (?:its )?price cuts?'),
    EventRule('regulation', '产品获批', '监管批准使该产品具备进入获准市场的条件，商业化规模仍需跟踪。', .72, .73, .78,
              r'@(?:的)?(?:新药|药品|产品|疫苗|器械).{0,12}(?:获批|获准上市)|\b(?:fda|ema|regulator) (?:approves|approved|clears|cleared)\s+@[’\x27]s\s+(?:drug|vaccine|device|treatment)\b'),
    EventRule('regulation', '产品出口受限', '报道指出该公司产品的一条出口渠道受到限制，受影响的销售额仍需披露。', -.76, .75, .74,
              r'\b(?:shuts?|closes?) (?:\w+[’\x27]s|the) (?:back[ -]?door|route) to @ (?:chips?|processors?|equipment)\b|\b(?:blocks?|bans?|restricts?) (?:the )?(?:exports?|shipments?) of @[’\x27]?s?\s+(?:chips?|processors?|equipment)\b|(?:限制|禁止)@(?:芯片|设备|产品)(?:对.{1,4})?出口'),
    EventRule('legal', '公司面临指控', '报道确认有人向该公司提出指控，法律或声誉风险的规模有待后续事实确认。', -.52, .59, .67,
              r'\b(?:accuse[sd]?|su(?:es|ed))\s+@(?:\s+of|\s+for|\b)|(?:起诉|指控)\s*@|@(?:遭到|面临|被)(?:正式)?(?:起诉|指控)'),
    EventRule('analyst', '外部需求预测上修', '外部机构提高了该公司产品的需求或出货预测，仍需订单和交付验证。', .58, .57, .64,
              r'\b(?:lift(?:s|ed)?|rais(?:es|ed)|revis(?:es|ed) up)\b.{0,40}@(?:[’\x27]s)?\s+.{0,30}\bforecast\b|\b(?:lift(?:s|ed)?|rais(?:es|ed))\b.{0,35}\bforecast for @'),
    EventRule('analyst', '外部需求预测下修', '外部机构下调了该公司产品的需求或出货预测，实际影响仍需经营数据确认。', -.58, .57, .64,
              r'\b(?:cuts?|lower(?:s|ed)?)\b.{0,40}@(?:[’\x27]s)?\s+.{0,30}\bforecast\b|\b(?:cuts?|lower(?:s|ed)?)\b.{0,35}\bforecast for @'),
)
COMPILED_RULES = tuple((rule, re.compile(rule.expression, re.I)) for rule in RULES)

# Compare like-for-like amounts even when the reporter uses a directionless verb
# such as “moved” or “调整为”. Date ranges and unsupported units are excluded.
_SCALES = {'k': 1e3, 'thousand': 1e3, 'm': 1e6, 'million': 1e6, 'bn': 1e9,
           'billion': 1e9, '万': 1e4, '亿': 1e8}
_CURRENCIES = {'$': 'USD', 'US$': 'USD', '美元': 'USD', '¥': 'CNY', '元': 'CNY', '人民币': 'CNY',
               'HK$': 'HKD', '港元': 'HKD', '€': 'EUR', '欧元': 'EUR', '£': 'GBP'}
_KINDS = r'percent(?:age points?)?|[%％]|元|美元|港元|欧元|USD|CNY|EUR|HKD|GBP'
_MEASURE = re.compile(rf'{COST}|{PAYOUT}|{METRIC}', re.I)


def _amount(prefix: str) -> str:
    return (rf'(?P<{prefix}_currency>US\$|HK\$|USD|EUR|CNY|GBP|HKD|[¥$€£])?\s*'
            rf'(?P<{prefix}_number>[+-]?\d+(?:,\d{{3}})*(?:\.\d+)?)\s*'
            rf'(?P<{prefix}_scale>thousand|million|billion|bn|[mk](?![a-z])|万|亿)?\s*'
            rf'(?P<{prefix}_kind>{_KINDS})?')


_VALUES = re.compile(rf'(?:from\s+|由|从){_amount("old")}\s*(?:(?:增加|提高|上升|下降|减少|降低|调整|变)(?:为|至|到)|升至|降至|至|到|变为|to\s+|→){_amount("new")}', re.I)
_REVERSED_VALUES = re.compile(rf'(?:为|达|报|at\s+|of\s+){_amount("new")}\s*(?:(?:compared (?:with|to)|versus|vs\.?)\s+|上年同期为|去年同期为){_amount("old")}', re.I)


def _comparable_change(text: str) -> tuple[str, dict] | None:
    metric = _MEASURE.search(text)
    if not metric:
        return None
    remainder = text[metric.end():]
    pair = _VALUES.search(remainder) or _REVERSED_VALUES.search(remainder)
    if not pair or pair.start() > 36:
        return None
    bridge = remainder[:pair.start()]
    if _MEASURE.search(bridge) or re.search(r'价格|股价|\b(?:stock|shares?|price|customer|supplier|orders?)\b', bridge, re.I):
        return None
    values = {}
    scales = {}
    kinds = {}
    for side in ('old', 'new'):
        currency = (pair[f'{side}_currency'] or '').upper()
        unit = (pair[f'{side}_kind'] or '').upper()
        scale = (pair[f'{side}_scale'] or '').lower()
        kinds[side] = (_CURRENCIES.get(currency, currency) or _CURRENCIES.get(unit, unit)).replace('％', '%')
        if kinds[side].startswith('PERCENT'):
            kinds[side] = '%'
        scales[side] = scale
        values[side] = float(pair[f'{side}_number'].replace(',', '')) * _SCALES.get(scale, 1.)
    if not (any(kinds.values()) or any(scales.values())) or (all(kinds.values()) and kinds['old'] != kinds['new']):
        return None
    # A lone multiplier (e.g. “from 2 to 3 billion”) may apply to both figures.
    # Leave that interpretation open unless each side specifies its scale.
    if bool(scales['old']) != bool(scales['new']) or values['old'] == values['new']:
        return None
    increasing = values['new'] > values['old']
    label = ('经营成本上升' if increasing else '经营成本下降') if re.fullmatch(COST, metric[0], re.I) else (
        ('已兑现股东回报' if increasing else '股东回报削减') if re.fullmatch(PAYOUT, metric[0], re.I) else
        ('经营指标增长' if increasing else '经营指标下降'))
    if re.search(GUIDANCE, bridge, re.I):
        label = '业绩指引上调' if increasing else '业绩指引下调'
    detail = dict(measure=metric[0], previous_value=values['old'], current_value=values['new'],
                  unit=kinds['new'] or kinds['old'] or 'units')
    if values['old'] > 0:
        detail['change_pct'] = round(abs(values['new'] - values['old']) / values['old'] * 100, 3)
    return label, detail


_LOSS = r'(?:净亏损|经营亏损|营业亏损|亏损额?|(?:net |operating )loss(?:es)?)'
_REPORTED_MEASURE = re.compile(rf'{_LOSS}|{COST}|{PAYOUT}|{METRIC}', re.I)
_Y = r'同比|(?:较|比)(?:上年|去年)(?:同期|度)?|\b(?:y/?o/?y|year.over.year|year.on.year|year.earlier|last year|prior.year|year.ago)\b'
_Q = r'环比|较上季(?:度)?|\b(?:q/?o/?q|sequential(?:ly)?|quarter.over.quarter|prior quarter|previous quarter|preceding quarter|last quarter)\b'
_VALUE = r'\d[\d,.]*\s*(?:%|％|亿元|万元|元|美元|港元|million|billion|thousand|percent|bn\b|m\b)|(?:[$¥£€]|USD|HKD|CNY|EUR)\s*[+-]?\d'
_UP = rf'(?:同比增长|{RISE}|increas(?:ing|e)|growth\b|up\b|higher\b|rising|an? increase(?: of)?|an? rise(?: of)?)'
_DOWN = rf'(?:{FALL}|decreas(?:ing|e)|down\b|lower\b|falling|a decrease(?: of)?|a decline(?: of)?|a reduction(?: of)?)'
_NARROW = r'(?:收窄|缩窄|缩小|narrow(?:ed|s|ing)?|contract(?:ed|s|ing)?)'
_WIDEN = r'(?:扩大|加大|widen(?:ed|s|ing)?|deepened)'
_PCT_VALUE = re.compile(r'([\d]+(?:\.\d+)?)\s*(?:%|％|percent\b)', re.I)
_FIRST_CHANGE = re.compile(rf'^\s*(?:(?:representing|reflecting|which (?:was|is)|较上年同期|较上年|比上年|同比|环比|较上季度|较去年同期|year.over.year|sequentially)\s*)*(?P<change>{_UP}|{_DOWN}|{_NARROW}|{_WIDEN})', re.I)
_PERCENT_FIRST = re.compile(rf'^\s*(?:(?:representing|reflecting|an?|which was|同比|环比)\s*)*\d+(?:\.\d+)?\s*(?:%|percent)\s+(?P<change>{_UP}|{_DOWN}|decline|reduction|{_NARROW}|{_WIDEN})', re.I)
_RATE = re.compile(r'增(?:长率|速)|增长速度|(?:revenue |profit |sales )?growth(?: rate)?', re.I)
_SLOW = re.compile(r'放缓|减速|减慢|降速|slow(?:ed|s|ing)?|decelerat(?:ed|es|ing)', re.I)
_FAST = re.compile(r'加速|提速|accelerat(?:ed|es|ing)|pick(?:s|ed)? up', re.I)


def _basis(text: str) -> str:
    if re.search(_Y, text, re.I):
        return '同比'
    if re.search(_Q, text, re.I):
        return '环比'
    return ''


def _rate_change(text: str) -> int:
    rate = _RATE.search(text)
    if not rate:
        return 0
    after = text[rate.end():rate.end() + 40]
    if _SLOW.search(after) or re.match(MOD + FALL, after, re.I):
        return -1
    if _FAST.search(after) or re.match(MOD + RISE, after, re.I):
        return 1
    return 0


def _report_signals(item: NewsItem, clauses: list[dict]) -> list[dict]:
    """Bind a reported figure and its adjacent comparison within one issuer's assertion."""
    signals = []
    anchor = None
    for clause in clauses:
        original = clause['text']
        if not clause['belongs_to_target'] or clause['status'] != 'asserted':
            anchor = None
            continue
        metrics = list(_REPORTED_MEASURE.finditer(original))
        own = len(metrics) == 1
        continuous = (anchor and not metrics and clause['attribution'] == 'continuation'
                      and clause['field'] == anchor['field'] and clause['owner'] == anchor['owner']
                      and clause.get('connector') in {',', '，', 'and', 'but', 'while', 'whereas', '但', '但是', '且', '而'})
        if not (own or continuous):
            anchor = None
            continue
        if own:
            metric = metrics[0]
            name = metric[0]
            tail = original[metric.end():].strip()
            anchor = dict(measure=name, quote=original, field=clause['field'], owner=clause['owner'])
        else:
            # Strictly limit an implied subject to a comparative predicate.
            # A new sentence or a new issuer always requires fresh attribution.
            name = anchor['measure']
            tail = original
            if not (_FIRST_CHANGE.match(tail) or _PERCENT_FIRST.match(tail)):
                anchor = None
                continue

        is_loss = re.fullmatch(_LOSS, name, re.I) is not None
        is_cost = re.fullmatch(COST, name, re.I) is not None
        basis = _basis(tail)
        change = _FIRST_CHANGE.match(tail) or _PERCENT_FIRST.match(tail)
        area = reason = ''
        exposure = 0.
        rate = _rate_change(original)
        if own and rate:
            slower = rate < 0
            area, exposure = ('经营增速放缓', -.47) if slower else ('经营增速加快', .47)
            reason = '报道披露了增长速度的变化，经营指标的绝对水平需要另行比较。'
        elif change:
            word = change['change']
            rising = bool(re.fullmatch(_UP + '|' + _WIDEN, word, re.I))
            if is_loss:
                area, exposure = ('亏损扩大', -.83) if rising else ('亏损收窄', .73)
                reason = '本期亏损与比较期之间的变化反映了经营结果的改善或恶化。'
            elif not own or basis:
                if is_cost:
                    area, exposure = ('经营成本上升', -.62) if rising else ('经营成本下降', .62)
                elif re.fullmatch(PAYOUT, name, re.I):
                    area, exposure = ('已兑现股东回报', .75) if rising else ('股东回报削减', -.76)
                else:
                    area, exposure = ('经营指标增长', .77) if rising else ('经营指标下降', -.77)
                reason = f'报道披露的{name}较比较基期{"上升" if rising else "下降"}。'
        elif own and is_loss and (re.match(rf'^(?:(?:额|为|达|录得|约|是|of|was|totaled|amounted to|stood at|is|:|：)\s*)*(?={_VALUE})', tail, re.I)
                                  or re.search(rf'(?:{_VALUE})\s*$', original[:metric.start()], re.I)):
            area, exposure = '本期净亏损', -.52
            reason = '已披露的亏损金额显示本期经营承压，趋势强弱还需与同期数据比较。'
        if not area:
            continue
        # Do not score an unanchored "up" as a reported operating change.
        if not own and not (basis or _PCT_VALUE.search(tail) or is_loss):
            anchor = None
            continue
        event = dict(event='capital_action' if re.fullmatch(PAYOUT, name, re.I) else 'earnings', area=area,
                     reason=reason, field=clause['field'], quote=original, exposure=exposure,
                     importance=.55 if area == '本期净亏损' else .72, confidence=.78,
                     measure=name, comparison_period=basis, published_at=iso_utc(item.published_at))
        if not own:
            event['measure_quote'] = anchor['quote']
        pct = _PCT_VALUE.search(tail[change.start():] if change else '')
        if pct:
            event['change_pct'] = float(pct[1])
            event['importance'] = min(.9, event['importance'] + min(.16, float(pct[1]) / 100))
        signals.append(event)
    return signals


_TABLE_METRIC = r'(?:归母净利润|扣非净利润|净利润|营业利润|利润总额|营业收入|营业额|销售额)'
_TABLE_UNIT = r'(?:(?:人民币|美元|港币|港元)?(?:万亿|亿|百万|万|千|百)?元|美元|港元)'
_TABLE_NUMBER = r'[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
_TABLE_CELL = rf'(?P<year>20\d{{2}})\s*年\s*[:：]?\s*(?P<value>{_TABLE_NUMBER})\s*(?P<cell_unit>{_TABLE_UNIT})?'
_TABLE_START = re.compile(rf'(?:合并|本公司|归属于(?:上市公司|母公司)(?:普通股)?股东的|归属于母公司所有者的)*'
                          rf'(?P<metric>{_TABLE_METRIC})\s*[(（]\s*(?:单位\s*[:：]\s*)?(?P<unit>{_TABLE_UNIT})\s*[)）]\s*[:：]\s*{_TABLE_CELL}')
_TABLE_PRIOR = re.compile(_TABLE_CELL)
_TABLE_CHANGE = re.compile(r'本年比上年(?:增减|变动|变化)\s*[:：]?\s*(?P<pct>[+＋\-−－]\s*\d+(?:\.\d+)?)\s*[%％]')


def _annual_table_signals(item: NewsItem, clauses: list[dict], issuer: re.Pattern | None) -> list[dict]:
    """Use an identified annual row only when both amounts reproduce its signed change."""
    found = []
    for head, prior, delta in zip(clauses, clauses[1:], clauses[2:]):
        cells = (head, prior, delta)
        if (not all(c['belongs_to_target'] and c['status'] == 'asserted' for c in cells)
                or len({(c['field'], c['owner']) for c in cells}) != 1
                or prior['connector'] not in {';', '；'} or delta['connector'] not in {';', '；'}):
            continue
        header = head['text']
        if issuer and (match := issuer.match(header)):
            header = header[match.end():].lstrip(' ：:')
        current = _TABLE_START.fullmatch(header)
        previous = _TABLE_PRIOR.fullmatch(prior['text'])
        change = _TABLE_CHANGE.fullmatch(delta['text'].rstrip('。.;；'))
        if not (current and previous and change):
            continue
        unit = current['unit']
        year = int(current['year'])
        if (year != int(previous['year']) + 1 or year not in {item.published_at.year, item.published_at.year - 1}
                or any(c['cell_unit'] not in (None, unit) for c in (current, previous))):
            continue
        old, new = (float(c['value'].replace(',', '')) for c in (previous, current))
        if old <= 0 or old == new:
            continue
        signed = change['pct'].translate(str.maketrans({'＋': '+', '−': '-', '－': '-', ' ': ''}))
        pct = float(signed)
        precision = len(signed.partition('.')[2])
        calculated = (new - old) / old * 100
        if pct == 0 or (pct > 0) != (calculated > 0) or abs(pct - calculated) > .5 * 10 ** -precision + 1e-8:
            continue
        rising = pct > 0
        metric = current['metric']
        found.append(dict(event='earnings', area='经营指标增长' if rising else '经营指标下降',
                          reason=f'{year}年{metric}为{new:,.2f}{unit}，上年为{old:,.2f}{unit}，与披露的同比变动{pct:+g}%一致。',
                          field=head['field'], quote=delta['text'], measure_quote=head['text'], prior_quote=prior['text'],
                          exposure=.77 if rising else -.77, importance=.72 + min(.16, abs(pct) / 100), confidence=.82,
                          measure=metric, comparison_period='同比', previous_period=previous['year'], current_period=current['year'],
                          unit=unit, previous_value=old, current_value=new, change_pct=abs(pct), reported_change_pct=pct,
                          published_at=iso_utc(item.published_at)))
    return found

# Disclosed events whose text alone supplies no directional change. A verified
# directional event elsewhere in the story always takes precedence.
DISCLOSURES = (
    ('product', '专利申请公开', r'(?:公布|公开|提交)(?:了)?(?:一项|新的)?(?:国际)?专利申请|\b(?:files?|filed|publishes?|published) (?:a |an |its )?(?:new |international )?patent application\b'),
    ('guidance', '指引维持', r'(?:维持|重申)(?:原有|全年|季度)?(?:业绩|盈利|营收)?指引|\b(?:maintains?|reaffirms?|reiterates?) (?:its |full.year |quarterly )*(?:guidance|outlook)\b'),
    ('management', '会议排期', r'(?:将于|定于).{0,16}召开.{0,8}(?:股东大会|股东会|业绩说明会)|\b(?:schedules?|sets? the date for) (?:its |the )?(?:annual shareholder meeting|earnings call)\b'),
    ('capital_action', '持股变动申报', r'\bform 4\b'),
)


def nondirectional_disclosure(clauses: list[dict]) -> tuple[str, str] | None:
    for clause in clauses:
        if clause['status'] != 'asserted':
            continue
        for event, area, expression in DISCLOSURES:
            if re.search(expression, clause['text'], re.I):
                if area == '持股变动申报' and any(re.search(r'\b(?:sell|sells|sold|buys?|bought|sale|purchase)\b', c['text'], re.I) for c in clauses):
                    continue
                return event, area
    return None


def missing_operating_evidence(item: NewsItem) -> str:
    title = item.title.casefold()
    if item.symbol == 'AAPL' and re.search(r'\bapple (?:farm|orchard|region|growers?|harvest)\b', title):
        return '标题中的 apple 指向农业语境，缺少与苹果公司业务的直接关联。'
    if re.search(r'\b(?:cyber monday|black friday|gift card|coupon)\b|黑色星期五|网络星期一', title):
        return '零售促销报道缺少发行人的销量、实际成交价或毛利变化。'
    if re.search(r'\b(?:how to|free download|download and install|setting up|user guide)\b|使用教程|下载安装', title):
        return '内容属于产品使用或下载信息，缺少对公司经营产生影响的证据。'
    if re.match(r'\s*(?:why|will|what|could|is|can|should)\b', title) and '?' in title:
        return '标题提出问题，现有正文尚未给出可归属于该公司的方向证据。'
    return '影响盈利、现金流或估值的具体事实'


@lru_cache(maxsize=512)
def _issuer_pattern(names: tuple[str, ...]) -> re.Pattern:
    aliases = [rf'(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])' if name.isascii() else re.escape(name)
               for name in names]
    return re.compile('|'.join(aliases), re.I)


def financial_evidence(item: NewsItem, clauses: list[dict]) -> list[dict]:
    names = {item.target_name, *item.target_aliases, *SOCIAL_COMPANY_NAMES.get((item.market, item.symbol), ())} - {''}
    if item.symbol not in AMBIGUOUS_TICKERS:
        names.add(item.symbol)
    issuer = _issuer_pattern(tuple(sorted(names, key=lambda name: (-len(name), name)))) if names else None
    best = {}
    for i, clause in enumerate(clauses):
        multiple_companies = clause['attribution'] == 'ambiguous'
        if not clause['belongs_to_target'] and not multiple_companies:
            continue
        status = clause['statement_status'] if multiple_companies else clause['status']
        if status not in {'asserted', 'opinion', 'conditional'}:
            continue
        original = clause['text']
        marked = issuer.sub('@', original) if issuer else original
        rate = _rate_change(marked)
        comparison = _comparable_change(marked) if not multiple_companies and status == 'asserted' else None
        for rule, pattern in COMPILED_RULES:
            if rate and rule.area in {'经营指标增长', '经营指标下降'}:
                continue
            # An explicit grammatical role can resolve a multi-issuer clause.
            # Generic growth/profit words cannot resolve which company reported them.
            if multiple_companies and '@' not in rule.expression:
                continue
            subject_context = ''
            match = pattern.search(marked)
            numeric = comparison[1] if comparison and comparison[0] == rule.area else {}
            if (not match and rule.area == '采购议价受阻' and i and clause['continues_assertion']
                    and clauses[i - 1]['field'] == clause['field'] and clauses[i - 1]['status'] == 'asserted'
                    and issuer and re.search(r'@[’\x27]s\s+(?:[\w-]+\s+){0,2}suppliers?\b', issuer.sub('@', clauses[i - 1]['text']), re.I)):
                match = re.match(r'(?:refus(?:e|ing)|reject(?:ed|ing)?)\s+(?:its )?price[- ]cut (?:demands?|requests?)\b', marked, re.I)
                subject_context = clauses[i - 1]['text']
            if not (match or numeric):
                continue
            if rule.area == '已获订单' and re.search(r'\b(?:its|a|the|previously|already)\s+$', marked[:match.start()], re.I):
                continue
            # A confirmed revision is an event. Its forecast is still uncertain.
            # Conditional language elsewhere must never promote speculation to fact.
            if status == 'conditional':
                actual_rejection = rule.area == '采购议价受阻' and re.match(r'\s+which (?:may|might|could)\b', marked[match.end():], re.I)
                forecast_revision = rule.event == 'analyst' and not re.search(r'\b(?:could|might|may|if|will|would|whether)\b|若|可能', marked, re.I)
                company_revision = rule.event == 'guidance' and re.search(r'(?:@|\bthe company|\bcompany|公司)[：:\s]*(?:has |现|宣布|正式|已)?$', marked[:match.start()], re.I)
                if not (actual_rejection or forecast_revision or company_revision) or re.search(r'\b(?:if|might|may|could|would|will|whether)\b|可能|尚待|能否|如果|若', marked[:match.start()], re.I):
                    continue
            if rule.event == 'analyst' and any(int(year) < item.published_at.year for year in re.findall(r'\b(20\d\d)\b', match[0])):
                continue
            if rule.area == '由盈转亏' and re.search(r'year.earlier|prior.year', match[0], re.I):
                prior = clauses[i - 1] if i and clauses[i - 1]['field'] == clause['field'] else {}
                if not re.search(r'\b(?:net )?loss\b', marked[:match.start()], re.I) and not (
                        clause['continues_assertion'] and prior.get('status') == 'asserted' and re.search(r'\b(?:net )?loss\b', prior['text'], re.I)):
                    continue
            # A competitor's results in the same sentence do not belong to the issuer.
            if match and '@' not in rule.expression and re.search(r'\b(?:customer|supplier|rival|competitor|partner)[’\x27]s\s*$|(?:竞争对手|客户|供应商)(?:的)?$', marked[:match.start()], re.I):
                continue
            pct = numeric.get('change_pct') or (match.groupdict().get('pct') if match else None)
            # Only a change attached to the operating metric can alter materiality.
            importance = round(min(.95, rule.importance + min(float(pct) / 100, .16)), 3) if pct else rule.importance
            evidence = dict(event=rule.event, area=rule.area, reason=rule.reason, field=clause['field'],
                            quote=original, exposure=rule.exposure, importance=importance, confidence=rule.confidence,
                            published_at=iso_utc(item.published_at), comparison_period=_basis(original))
            if subject_context:
                evidence['subject_context'] = subject_context
            if numeric:
                evidence.update(numeric)
            if pct:
                evidence['change_pct'] = float(pct)
            if rule.area not in best or importance > best[rule.area]['importance']:
                best[rule.area] = evidence
    report = _report_signals(item, clauses) + _annual_table_signals(item, clauses, issuer)
    changes = {(s['field'], s.get('measure_quote', s['quote'])) for s in report if s['area'] in {'亏损扩大', '亏损收窄'}}
    merged = {(s['area'], s.get('comparison_period', '')): s for s in best.values()}
    for s in report:
        if s['area'] == '本期净亏损' and (s['field'], s['quote']) in changes:
            continue
        key = s['area'], s['comparison_period']
        previous = merged.get(key)
        if previous and ('previous_value' in previous or s['importance'] < previous['importance']):
            continue
        merged[key] = s
    return sorted(merged.values(), key=lambda row: -abs(row['exposure']) * row['importance'] * row['confidence'])
