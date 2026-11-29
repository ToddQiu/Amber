"""Offline PDF rendering of saved briefings and instrument analyses."""
from __future__ import annotations

import math
import os
import re
import threading
from datetime import datetime
from html import escape
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle


_RENDER_LOCK = threading.Lock()  # ReportLab font subsetting uses shared font objects.
_INK = colors.HexColor("#263448")
_MUTED = colors.HexColor("#657187")
_BLUE = colors.HexColor("#285bb3")
_UP = "#bd3546"
_DOWN = "#178166"
_REFERENCE = re.compile(r"\[([QNE]\d+)\]")
SIGNALS = {"bullish": "利多", "bearish": "利空", "neutral": "中性", "mixed": "多空分歧", "unknown": "待核实"}
STATUSES = {"ready": "完整", "partial": "部分可用", "unavailable": "不可用", "checked": "已核对", "missing_quote": "缺少有效收盘行情"}
ROLES = {"index": "本市场指数", "overseas": "外盘参考", "holding": "持仓", "whitelist": "白名单"}
MARKET_NAMES = {"CN": "A股", "US": "美股", "HK": "港股", "KR": "韩股"}
CHECKPOINTS = (("intraday", "首个后续交易日盘中"), ("next_day", "首个后续交易日收盘"), ("week", "一周后（第5个交易日）"))
CHECKPOINT_LABELS = {"pending": "待到期", "unavailable": "缺少数据", "aligned": "方向一致",
                     "opposed": "方向相反", "flat": "表现持平", "observed": "已观察"}


def _font_paths():
    # Use fonts licensed on the user's computer. Never copy Windows fonts into
    # the application package. TTFont embeds only the glyphs used by this PDF.
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    return [windows / name for name in ("simkai.ttf", "msyh.ttc", "simhei.ttf", "malgun.ttf")] + [
        Path("/usr/share/fonts/truetype/arphic/ukai.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"),
        Path("/usr/share/fonts/truetype/arphic/uming.ttc"),
    ]


def _fonts():
    result = []
    for index, path in enumerate(_font_paths()):
        if not path.is_file():
            continue
        name = f"STockBriefing{index}"
        try:
            if name not in pdfmetrics.getRegisteredFontNames():
                candidate = TTFont(name, str(path))
                # OS/2 embedding flags: restricted, no subsetting, or bitmap only.
                # None of these can be satisfied by our subset-outline PDFs.
                flags = int.from_bytes(candidate.face.get_table("OS/2")[8:10], "big")
                if flags & 0x0302:
                    continue
                pdfmetrics.registerFont(candidate)
            font = pdfmetrics.getFont(name)
            result.append((name, font.face.charToGlyph))
        except Exception:
            continue
    if not result or not any(ord("报") in cmap for _, cmap in result):
        raise ValueError("未找到可嵌入的中文字体；请安装 Windows 中文字体（楷体、微软雅黑或黑体）后重试")
    # The first usable Chinese font is the document font; other local fonts
    # cover foreign names such as Hangul without replacing Chinese typography.
    result.sort(key=lambda row: ord("报") not in row[1])
    return result


def _number(value, *, percent=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return "暂无"
    return f"{value:+.2f}%" if percent else f"{value:,.4f}".rstrip("0").rstrip(".")


def _font_markup(value, fonts, unsupported):
    value = "暂无" if value is None or value == "" else str(value)
    face = fonts[0][0]
    parts, current, buffer = [], face, []
    for char in value.replace("\r\n", "\n").replace("\r", "\n"):
        if char == "\n":
            name = current
        else:
            name = next((name for name, cmap in fonts if ord(char) in cmap), None)
            if name is None:
                if char.isspace():
                    char, name = " ", face
                else:
                    unsupported.add(ord(char))
                    char, name = f"[U+{ord(char):04X}]", face
        if name != current:
            parts.append(f'<font name="{current}">{escape("".join(buffer)).replace(chr(10), "<br/>")}</font>')
            buffer, current = [], name
        buffer.append(char)
    parts.append(f'<font name="{current}">{escape("".join(buffer)).replace(chr(10), "<br/>")}</font>')
    return "".join(parts)


def _linked(markup, url):
    try:
        valid = urlsplit(str(url or ""))
        safe = valid.scheme in {"http", "https"} and bool(valid.netloc)
    except ValueError:
        safe = False
    return f'<link href="{escape(str(url), quote=True)}" color="#285bb3">{markup}</link>' if safe else markup


def render_instrument_analysis_pdf(name, target, analysis, *, previous=False):
    return _render_analysis_pdf(name, [(name, target, analysis, previous)], portfolio=False)


def render_portfolio_analysis_pdf(name, entries, *, outcomes=None, generated_at=None, portfolio_analysis=None):
    return _render_analysis_pdf(name, entries, portfolio=True, outcomes=outcomes, generated_at=generated_at, portfolio_analysis=portfolio_analysis)


def _render_analysis_pdf(name, entries, *, portfolio, outcomes=None, generated_at=None, portfolio_analysis=None):
    output = BytesIO()
    with _RENDER_LOCK:
        fonts = _fonts()
        face = fonts[0][0]
        unsupported = set()
        body = ParagraphStyle("instrument-body", fontName=face, fontSize=11, leading=18, wordWrap="CJK",
                              textColor=_INK, spaceAfter=8)
        title = ParagraphStyle("instrument-title", parent=body, fontSize=23, leading=29, spaceAfter=8)
        heading = ParagraphStyle("instrument-heading", parent=body, fontSize=13, leading=19,
                                 textColor=_BLUE, spaceBefore=8, spaceAfter=4, keepWithNext=True)
        small = ParagraphStyle("instrument-source", parent=body, fontSize=8.5, leading=12,
                               textColor=_MUTED, spaceAfter=5)
        table_body = ParagraphStyle("instrument-table", parent=body, fontSize=10, leading=15, spaceAfter=0)
        refs = re.compile(r"[\[【［]([QFNPT]\d+)[\]】］]")

        def text(value):
            return _font_markup(value, fonts, unsupported)

        def timestamp(value):
            if not value or len(value) == 10:
                return value or "时间待核实"
            try:
                stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
                return stamp.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S 北京时间") if stamp.tzinfo else value
            except ValueError:
                return value

        def instrument_section(instrument, target, analysis, previous):
            inputs = analysis.get("data_inputs")
            evidence = {row["id"]: row for row in [*(inputs or []), *analysis.get("evidence", [])]}
            asset_type = str(analysis.get("asset_type") or "").lower()
            fund = asset_type in {"etf", "etn", "fund"}
            report_label = "ETF分析" if asset_type in {"etf", "etn"} else "基金分析" if fund else "个股分析"

            def para(value, style=body):
                markup = []
                for index, part in enumerate(refs.split(str(value))):
                    if index % 2 and part in evidence:
                        marker = _linked(text(f"[{part}]"), evidence[part].get("url"))
                        markup.append(f'<super size="7" rise="3">{marker}</super>')
                    elif part:
                        markup.append(text(f"[{part}]" if index % 2 else part))
                return Paragraph("".join(markup), style)

            def data_table(headers, rows, widths):
                cells = [[para(value, table_body) for value in row] for row in [headers, *rows]]
                result = Table(cells, colWidths=[width * mm for width in widths], hAlign="LEFT", repeatRows=1)
                result.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f8")),
                    ("LINEBELOW", (0, 0), (-1, -1), .35, colors.HexColor("#dfe5ed")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]))
                return result

            def source_line(row):
                source = f"[{row['id']}] {row.get('source') or '来源待核实'}  ·  {timestamp(row.get('as_of'))}"
                return Paragraph(_linked(text(source), row.get("url")), small)

            metadata = [target, analysis.get("workflow"), analysis.get("model"),
                        timestamp(analysis.get("generated_at"))]
            story = [para("STock  /  " + report_label, small), para(instrument, title),
                     para("  ·  ".join(filter(None, metadata)), small)]
            if previous:
                story.append(para("上次已生成的分析", small))
            if analysis.get('custom_analysis'):
                story.extend([para('自定义 Skill 分析', heading), para(analysis['custom_analysis'])])
            rating = f"研究评级  {analysis.get('rating') or '待评级'}" if analysis.get("summary") else "本轮 AI 判断暂未生成"
            story.append(para(rating, heading))
            for key, label in (("summary", "综合判断"), ("rating_reason", "评级依据"),
                               ("risks", "风险与反证"), ("rating_condition", "复核条件"),
                               ("drivers", "驱动因素"), ("watch", "观察重点")):
                if analysis.get(key):
                    story.extend([para(label, heading), para(analysis[key])])
            listed = set()
            detailed = analysis.get("report_sections")
            profiles = [row for row in inputs or [] if row.get("fields") and
                        (row["kind"] == "profile" or fund and row["kind"] == "fundamental")]
            if detailed is not None or profiles:
                story.append(para("产品基本资料" if fund else "公司基本资料", heading))
                labels = {"company_name": "公司名称", "business": "主营业务", "description": "公司简介",
                          "founded_date": "成立／登记日期（来源口径）", "listing_date": "上市日期",
                          "industry": "行业", "sector": "板块", "location": "所在地", "website": "公司网站",
                          "name": "证券名称", "asset_type": "证券类型", "investment_focus": "投资方向",
                          "market": "市场", "symbol": "证券代码"}
                if not profiles:
                    story.append(para("本轮未取得可核验的基本资料。", small))
                for row in profiles:
                    fields = row["fields"]
                    details = [[labels.get(key, key), value if value not in (None, "") else "本轮未取得披露"]
                               for key, value in fields.items() if key not in {"business", "description"}]
                    if not fund and row["kind"] == "profile" and "company_name" in fields and "founded_date" not in fields:
                        details.append(["成立／登记日期（来源口径）", "本轮未取得披露"])
                    if details:
                        story.append(data_table(["项目", "资料"], details, [39, 135]))
                    for key in ("business", "description"):
                        if fields.get(key):
                            story.extend([para(labels[key], heading), para(fields[key])])
                    story.append(source_line(row))
                    listed.add(row["id"])
            if fund and (detailed is not None or any(row.get("holdings") for row in inputs or [])):
                story.append(para("底层持仓穿透", heading))
                holdings_sources = [row for row in inputs or [] if row.get("holdings")]
                if not holdings_sources:
                    story.append(para("本轮未取得可核验的底层持仓披露，无法确认成分权重及行业敞口。", small))
                for row in holdings_sources:
                    basis = row.get("weight_basis") or row.get("coverage")
                    reference = basis in {"notional_exposure", "index_reference"}
                    weight_label = ("名义敞口 / 权重" if basis == "notional_exposure" else
                                    "参考指数权重" if basis == "index_reference" else "占基金净值")
                    story.append(para(f"披露期／数据日期  {timestamp(row.get('as_of'))}", small))
                    if reference and row.get("label"):
                        story.append(para(row["label"], small))
                    holdings = sorted(row["holdings"], key=lambda position: position.get("weight") or 0, reverse=True)[:20]
                    positions = [[position.get("name") or "名称待核实", position.get("symbol") or "待核实",
                                  f"{position['weight']:.2f}%" if isinstance(position.get("weight"), (float, int)) else "待核实"]
                                 for position in holdings]
                    if len(row["holdings"]) > len(holdings):
                        shown = sum(position.get("weight") or 0 for position in holdings)
                        story.append(para(f"本轮采集 {len(row['holdings'])} 项，表内列示权重最高 {len(holdings)} 项，合计 {shown:.2f}%。", small))
                    story.append(data_table(["底层标的", "代码", weight_label], positions, [89, 45, 40]))
                    coverage = row.get("coverage_pct")
                    if reference:
                        note = ("名义敞口可超过 100%，不用于计算账户市值或普通持仓覆盖比例。" if basis == "notional_exposure" else
                                "参考指数成分不是 ETN 实际持仓，不用于计算实际持仓覆盖比例。")
                        story.append(para(note, small))
                    elif isinstance(coverage, (float, int)):
                        story.append(para(f"本轮采集持仓权重合计 {coverage:.2f}% · 披露持仓不代表当前实时持仓。", small))
                    else:
                        story.append(para("持仓覆盖比例待核实；披露持仓不代表当前实时持仓。", small))
                    sectors = [] if reference else row.get("sectors") or []
                    if sectors:
                        story.append(para("已核实行业分布", heading))
                        story.append(data_table(["行业", "占基金净值"], [
                            [sector.get("name") or "行业待核实", f"{sector['weight']:.2f}%"]
                            for sector in sectors if isinstance(sector.get("weight"), (float, int))], [134, 40]))
                        classified = row.get("classification_coverage_pct")
                        if isinstance(classified, (float, int)):
                            story.append(para(f"已分类持仓覆盖 {classified:.2f}%；其余部分未推断行业。", small))
                    elif not reference:
                        story.append(para("未取得完整行业权重；不能将已披露重仓视为全部行业敞口。", small))
                    story.append(source_line(row))
                    listed.add(row["id"])
            if detailed is not None:
                sections = (("fund_analysis", "产品与基金基本面"), ("holdings_analysis", "持仓穿透分析"),
                            ("industry_analysis", "行业与产业链分析"), ("macro_analysis", "宏观环境判断"),
                            ("technical_analysis", "技术面分析")) if fund else (
                            ("business_analysis", "主营业务与商业模式"), ("fundamental_analysis", "公司基本面分析"),
                            ("macro_analysis", "宏观环境判断"), ("micro_analysis", "微观环境与竞争格局"),
                            ("technical_analysis", "技术面分析"))
                for key, caption in sections:
                    story.extend([para(caption, heading), para(detailed.get(key) or "本轮证据不足，尚未形成可核验判断。")])
            if inputs is not None:
                story.append(para("基本面、技术面与行情", heading))
                for kind, caption in (("fundamental", "ETF / 基金基本面" if fund else "公司基本面"),
                                      ("technical", "技术面 · 已完成日线"), ("quote", "行情 / 净值")):
                    rows = [row for row in inputs if row["kind"] == kind]
                    if rows and all(row["id"] in listed for row in rows):
                        continue
                    story.append(para(caption, heading))
                    if not rows:
                        story.append(para("本轮未取得可核验数据", small))
                    elif all(row.get("asset_class") == "filing_index" for row in rows):
                        story.append(para("本轮仅取得公告入口，财务数据待核对", small))
                    for row in rows:
                        if row["id"] in listed:
                            continue
                        listed.add(row["id"])
                        story.append(para(row["label"]))
                        story.append(source_line(row))
            sources = [(identifier, row) for identifier, row in evidence.items() if identifier not in listed]
            if sources:
                story.append(para("引用来源", heading))
                for identifier, row in sources:
                    label = f"[{identifier}] {row.get('label') or '来源'}"
                    details = f"  ·  {row.get('source') or '来源待核实'}  ·  {timestamp(row.get('as_of'))}"
                    story.append(Paragraph(_linked(text(label), row.get("url")) + text(details), small))
            return story

        story = []
        asset_type = str((entries[0][2] or {}).get("asset_type") or "").lower() if entries else ""
        label = "全组合 AI 分析" if portfolio else "ETF分析" if asset_type in {"etf", "etn"} else "基金分析" if asset_type == "fund" else "个股分析"
        if portfolio:
            outcomes = outcomes or {}
            available = sum(analysis is not None and target not in outcomes for _, target, analysis, _ in entries)
            story.extend([Paragraph(text(f"STock  /  {label}"), small), Paragraph(text(name), title)])
            if generated_at:
                story.append(Paragraph(text(f"本轮生成  {generated_at:%Y-%m-%d %H:%M:%S} 北京时间"), small))
            story.append(Paragraph(text(f"已收录 {available} / {len(entries)} 个持仓标的的 AI 判断"), heading))
            if generated_at:
                counts = {kind: sum(bool(analysis and any(row["kind"] == kind and row.get("asset_class") != "filing_index"
                                                        for row in analysis.get("data_inputs", [])))
                                    for _, _, analysis, _ in entries)
                          for kind in ("fundamental", "technical", "quote")}
                coverage = f"附数据的标的  ·  基本面 {counts['fundamental']}  ·  技术面 {counts['technical']}  ·  行情 {counts['quote']}"
                story.append(Paragraph(text(coverage), small))
            rows = [["标的", "代码", "评级", "分析状态"]]
            rows.extend([instrument, target, (analysis.get("rating") or "待评级") if analysis and target not in outcomes else "—",
                         outcomes.get(target) or (("上次已生成" if previous else "已生成") if analysis else "尚无分析")]
                        for instrument, target, analysis, previous in entries)
            cells = [[Paragraph(text(value), small if index else body) for value in row]
                     for index, row in enumerate(rows)]
            table = Table(cells, colWidths=[57*mm, 46*mm, 24*mm, 34*mm], hAlign="LEFT", repeatRows=1)
            table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f8")),
                                       ("LINEBELOW", (0, 0), (-1, -1), .35, colors.HexColor("#dfe5ed")),
                                       ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
            story.append(table)
            if portfolio_analysis:
                story.extend([Paragraph(text('组合 Skill 综合研判'), heading), Paragraph(text(portfolio_analysis), body)])
        for instrument, target, analysis, previous in entries:
            if analysis is not None:
                if story:
                    story.append(PageBreak())
                story.extend(instrument_section(instrument, target, analysis, previous))
        SimpleDocTemplate(output, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm,
                          topMargin=17*mm, bottomMargin=17*mm, title=f"{name} · {label}").build(story)
    return output.getvalue()


def write_briefing_pdf(record, destination):
    """Write a frozen ready/partial report, atomically; return the output Path."""
    if record.get("status") not in {"ready", "partial"} or not isinstance(record.get("report"), dict):
        raise ValueError("仅可导出已完成的早晚报")
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".pdf.tmp")
    with _RENDER_LOCK:
        try:
            _write(record, temporary)
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
    return destination


def _write(record, destination):
    from .briefing_digest_pdf import render_digest_pdf
    fonts = _fonts()
    unsupported = set()
    render_digest_pdf(record, destination, fonts, lambda value: _font_markup(value, fonts, unsupported))
