"""Presentation layout for frozen briefings. No data retrieval or score recomputation."""
from math import isfinite

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, PageBreak, Paragraph, Table, TableStyle, Flowable

PAGE_SIZE = (960, 540)  # 16:9, independent of a PowerPoint/Office installation.
INK = colors.HexColor("#243247")
BLUE = colors.HexColor("#285bb3")
MUTED = colors.HexColor("#657187")
PALE = colors.HexColor("#eef3fc")


def valid_score(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and 0 <= value <= 100


def cover(record, fonts, text, moment):
    from .briefing_sentiment import _stamp
    report = record["report"]
    face = fonts[0][0]
    def p(value, size=16, color=INK, space=10):
        return Paragraph(text(value), ParagraphStyle("slide-cover", fontName=face, fontSize=size,
                         leading=size * 1.4, textColor=color, wordWrap="CJK", spaceAfter=space))
    snapshot = report.get("sentiment_snapshot") or {}
    mood, cnn = snapshot.get("market_mood") or {}, snapshot.get("cnn") or {}
    cards = []
    for label, value, rating, when in (
        ("休市情绪" if mood.get("mode") == "offhours" else "综合市场情绪", mood.get("score"), mood.get("label"), mood.get("as_of")),
        ("CNN 恐惧与贪婪指数", cnn.get("score"), cnn.get("rating"), cnn.get("source_time")),
    ):
        cards.append([p(label, 15, BLUE), p(f"{value:.1f} / 100" if valid_score(value) else "暂无数据", 34),
                      p(rating or "本期未取得有效读数", 14), p(f"数据时间  {_stamp(when)} 北京时间", 11, MUTED, 0)])
    panel = Table([cards], colWidths=[432, 432])
    panel.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), PALE),
                              ("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 20), ("RIGHTPADDING", (0, 0), (-1, -1), 20),
                              ("TOPPADDING", (0, 0), (-1, -1), 18), ("BOTTOMPADDING", (0, 0), (-1, -1), 18)]))
    return [p(report.get("title") or "市场早晚报", 32),
            p(f"{report.get('session_date', '')}  ·  第{record.get('revision', 1)}版  ·  {'部分数据缺失' if record.get('status') == 'partial' else '已生成'}", 13, MUTED),
            panel, p("情绪为报告生成时快照；各项行情和依据的时间见后续页面。", 12, MUTED),
            p((report.get("narrative") or {}).get("headline") or report.get("summary") or "重点与完整依据见后续页面", 20),
            p(f"生成时间  {moment(report.get('generated_at'))}", 12, MUTED), PageBreak()]


class MarketBars(Flowable):
    """Diverging percentage bars, followed by the full source table."""
    def __init__(self, rows, face):
        super().__init__()
        self.rows = [row for row in rows if isinstance(row.get("change_pct"), (int, float))
                     and not isinstance(row.get("change_pct"), bool) and isfinite(row["change_pct"])]
        self.face = face
        self.width, self.height = 864, len(self.rows) * 28 + 18

    def draw(self):
        c = self.canv
        scale = max((abs(row["change_pct"]) for row in self.rows), default=1) or 1
        center, span = 540, 220
        c.setStrokeColor(colors.HexColor("#dce4f1"))
        c.line(center, 6, center, self.height)
        for index, row in enumerate(self.rows):
            y = self.height - 22 - index * 28
            delta = row["change_pct"]
            c.setFillColor(INK); c.setFont(self.face, 13)
            c.drawString(8, y, str(row.get("label") or row.get("market") or "指数"))
            c.setFillColor(colors.HexColor("#bd3546" if delta > 0 else "#178166"))
            length = abs(delta) / scale * span
            c.roundRect(center if delta >= 0 else center-length, y-2, max(.5, length), 13, 3, fill=1, stroke=0)
            c.drawRightString(856, y, f"({delta:+.2f}%)")


class SlideDocument(BaseDocTemplate):
    def __init__(self, destination, report, face):
        super().__init__(str(destination), pagesize=PAGE_SIZE, leftMargin=48, rightMargin=48,
                         topMargin=68, bottomMargin=38, title=str(report.get("title") or "STock 早晚报"), author="STock")
        self.report, self.face, self.section, self.section_count = report, face, "市场速览", 0
        self.addPageTemplates(PageTemplate(id="slides", frames=[Frame(42, 38, 876, 434, id="body")], onPageEnd=self.decorate))

    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph) and flowable.style.name in {"heading", "frontHeading", "sourceHeading"}:
            self.section = flowable.getPlainText()
            self.section_count += 1
            key = f"section-{self.section_count}"
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(self.section, key, 0, False)

    def decorate(self, canvas, doc):
        canvas.saveState()
        canvas.setFillColor(BLUE); canvas.rect(48, 497, 28, 3, fill=1, stroke=0)
        canvas.setFont(self.face, 12); canvas.drawString(88, 494, "STock  /  " + self.section)
        canvas.setFillColor(MUTED); canvas.setFont(self.face, 10)
        canvas.drawString(48, 20, f"{self.report.get('session_date', '')}  ·  生成时数据快照  ·  完整依据随页保留")
        canvas.drawRightString(912, 20, f"{doc.page:02d}")
        canvas.restoreState()


def paginate_sections(story):
    """Keep a topic on its own slides; long text/tables continue without shrinking."""
    result, in_section = [], False
    for item in story:
        section = isinstance(item, Paragraph) and item.style.name in {"heading", "frontHeading"}
        if section and in_section and result and not isinstance(result[-1], PageBreak):
            result.append(PageBreak())
        if section:
            in_section = True
        if isinstance(item, PageBreak) and (not result or isinstance(result[-1], PageBreak)):
            continue
        result.append(item)
    return result
