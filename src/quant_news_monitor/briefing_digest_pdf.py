"""Dense, two or three page briefings using the same frozen digest as the UI."""
from datetime import datetime
from zoneinfo import ZoneInfo
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

from .briefing_pdf_text import _linked

PAGE_SIZE = (960, 540)
INK, BLUE, MUTED, PALE, LINE = [colors.HexColor(s) for s in
    ('#243247', '#285bb3', '#657187', '#eef3fc', '#dce4f1')]


def render_digest_pdf(record, destination, fonts, text):
    from .briefing_digest import build_digest
    digest = build_digest(record['report'])
    face = fonts[0][0]
    canvas = Canvas(str(destination), pagesize=PAGE_SIZE)
    canvas.setTitle(digest['title'])
    canvas.setAuthor('STock')
    reasoning = digest.get('reasoning') or []
    focus_keys = ('watchpoints', 'portfolios', 'sectors', 'reviews')
    focus_count = sum(len(digest.get(key) or []) for key in focus_keys)
    inline_sectors = (0 < len(reasoning) <= 2 and bool(digest['sectors'])
                      and focus_count - len(digest['sectors']) <= 2)
    separate_focus = focus_count > (2 if reasoning else 6) and not inline_sectors
    total = 3 if separate_focus else 2

    def write(value, x, top, width, *, size=13, lines=2, color=INK, url=None):
        # Bound excerpts by lines; never shrink the type or clip rendered ink.
        value = str(value or '')
        if not value:
            return 0
        style = ParagraphStyle('digest', fontName=face, fontSize=size, leading=size*1.28,
                               textColor=color, wordWrap='CJK')
        def paragraph(content):
            markup = text(content)
            return Paragraph(_linked(markup, url) if url else markup, style)
        p = paragraph(value)
        _, height = p.wrap(width, 10000)
        limit = size*1.28*lines + .1
        if height > limit:
            low, high = 0, len(value)
            while low < high:
                middle = (low+high+1)//2
                _, h = paragraph(value[:middle].rstrip()+'…').wrap(width, 10000)
                if h <= limit:
                    low = middle
                else:
                    high = middle-1
            p = paragraph(value[:low].rstrip()+'…')
            _, height = p.wrap(width, 10000)
        p.drawOn(canvas, x, 540-top-height)
        return height

    def rect(x, top, width, height, fill):
        canvas.setFillColor(fill)
        canvas.rect(x, 540-top-height, width, height, stroke=0, fill=1)

    def rule(top, x=32, width=896):
        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(.5)
        canvas.line(x, 540-top, x+width, 540-top)

    def header(title, page):
        canvas.bookmarkPage('page-'+str(page))
        canvas.addOutlineEntry(title, 'page-'+str(page), 0, False)
        rect(32, 25, 4, 28, BLUE)
        write(title, 48, 24, 700, size=24, lines=1)
        write(f'STock  ·  {page} / {total}', 804, 28, 124, size=12, lines=1, color=BLUE)
        generated = digest['generated_at']
        try:
            moment = datetime.fromisoformat(generated.replace('Z', '+00:00'))
            generated = moment.astimezone(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S') if moment.tzinfo else generated
        except (ValueError, TypeError):
            pass
        write(f"{digest['session_date']}  ·  生成 {generated}  ·  第{record.get('revision', 1)}版",
              48, 58, 880, size=10, lines=1, color=MUTED)
        rule(506)
        write('来源与数据时间随条标注；完整资料见工作台本期「详细资料」。',
              32, 514, 850, size=9, lines=1, color=MUTED)

    def change_color(value):
        return colors.HexColor('#178166' if '-' in value or '−' in value else '#bd3546' if '+' in value else '#243247')

    header(digest['market_title'], 1)
    write(digest['market_note'], 32, 83, 896, size=10, lines=1, color=MUTED)
    write(digest['headline'], 32, 104, 896, size=15, lines=1)
    captured = (record['report'].get('sentiment_snapshot') or {}).get('captured_at')
    if captured:
        from .briefing_digest import _stamp
        write('情绪快照锁定 '+_stamp(captured), 32, 133, 896, size=8, lines=1, color=MUTED)
    rect(32, 150, 560, 25, PALE)
    write('主要指数', 40, 154, 275, size=12, lines=1, color=BLUE)
    write('收盘 / 最新', 328, 154, 132, size=12, lines=1, color=BLUE)
    write('涨跌幅', 475, 154, 100, size=12, lines=1, color=BLUE)
    for i, row in enumerate(digest['markets'][:8]):
        top = 182 + i*39
        write(row['name'], 40, top, 278, size=13, lines=1, url=row.get('url'))
        write(row['value'], 328, top, 138, size=14, lines=1)
        write(row['change'], 475, top, 110, size=13, lines=1, color=change_color(row['change']))
        write(row['meta'], 40, top+18, 538, size=9, lines=1, color=MUTED)
        rule(top+35, 32, 560)
    if not digest['markets']:
        write('本期未取得有效指数行情', 40, 190, 536, size=14, color=MUTED)
    rect(612, 150, 316, 25, PALE)
    write('跨资产', 620, 154, 300, size=12, lines=1, color=BLUE)
    for i, row in enumerate(digest['assets'][:4]):
        top = 182+i*44
        write(row['name'], 620, top, 300, size=12, lines=1, url=row.get('url'))
        write(' '.join(filter(None, (row['value'], row['change']))), 620, top+16, 300,
              size=12, lines=1, color=change_color(row['change']))
        write(row['meta'], 620, top+31, 300, size=8, lines=1, color=MUTED)
    if not digest['assets']:
        write('本期未取得跨资产快照', 620, 190, 300, size=12, color=MUTED)
    for i, item in enumerate(digest['metrics'][:2]):
        top = 371+i*61
        rect(612, top, 316, 55, PALE)
        write(item['label'], 622, top+5, 230, size=12, lines=1, color=BLUE)
        write(item['value'], 849, top+5, 70, size=19, lines=1)
        write(item['detail'], 622, top+23, 290, size=10, lines=1)
        write(item['meta'], 622, top+38, 290, size=8, lines=1, color=MUTED)
    canvas.showPage()

    combined = bool(focus_count) and not separate_focus
    header('关键驱动与反推' if reasoning else ('隔夜驱动与今日关注' if digest['kind']=='morning' else '今日驱动与后续关注') if combined
           else ('隔夜关键驱动' if digest['kind']=='morning' else '今日关键驱动'), 2)
    event_width = 550 if combined else 845
    if reasoning:
        for i, item in enumerate(reasoning[:3]):
            top = 82+i*140
            used = write(item['title'], 32, top, 574, size=12, lines=2, url=item.get('url'))
            for label, key, size, lines in [('反推', 'inference', 11, 3),
                                           ('其他解释', 'alternative', 10, 2),
                                           ('验证', 'validation', 10, 2)]:
                if item.get(key):
                    used += write(f'{label}｜{item[key]}', 32, top+used+1, 574,
                                  size=size, lines=lines, url=item.get(key + '_url')) + 1
            write(item.get('meta'), 32, top+used+1, 574, size=7.5, lines=1, color=MUTED)
            rule(top+139, 32, 574)
        if inline_sectors:
            top = 82+len(reasoning)*140
            rect(32, top, 574, 21, PALE)
            write('行业强弱', 40, top+2, 558, size=12, lines=1, color=BLUE)
            for i, item in enumerate(digest['sectors']):
                x, row_top = 40+(i%2)*291, top+25+(i//2)*55
                write(item['title'], x, row_top, 267, size=11, lines=1, url=item.get('url'))
                write(item['detail'], x, row_top+15, 267, size=10.5, lines=1)
                write(item['meta'], x, row_top+30, 267, size=7.5, lines=2, color=MUTED)
        rect(630, 87, 298, 22, PALE)
        write('关键事件', 638, 90, 282, size=12, lines=1, color=BLUE)
        for i, item in enumerate(digest['events'][:5]):
            top = 116+i*46
            height = write(item['title'], 638, top, 282, size=11, lines=2, url=item.get('url'))
            write(item['meta'], 638, top+height+1, 282, size=8, lines=1, color=MUTED)
        if not digest['events']:
            write('本期无符合时间窗口的重大事件。', 638, 116, 282, size=11, lines=2, color=MUTED)
    elif not digest['events']:
        write('本期没有筛选到符合时间窗口的重大事件。', 32, 110, 896, size=15)
    for i, item in enumerate([] if reasoning else digest['events'][:5]):
        top = 87+i*82
        write(f'{i+1:02d}', 32, top+1, 30, size=18, lines=1, color=BLUE)
        height = write(item['title'], 75, top, event_width, size=14, lines=2, url=item.get('url'))
        detail_height = 0
        if item['detail'] and item['detail'] != item['title']:
            detail_height = write(item['detail'], 75, top+height+2, event_width, size=12, lines=2)
        write(item['meta'], 75, top+height+detail_height+3, event_width, size=9, lines=1, color=MUTED)
        rule(top+80, 75, event_width)
    if combined:
        top = 350 if reasoning else 87
        x, width = (630, 298) if reasoning else (650, 278)
        for label, key in [('今日关注' if digest['kind']=='morning' else '后续关注', 'watchpoints'),
                           ('组合表现', 'portfolios'), ('行业强弱', 'sectors'), ('反推复核', 'reviews')]:
            rows = digest.get(key) or []
            if not rows or (inline_sectors and key == 'sectors'):
                continue
            rect(x, top, width, 20, PALE)
            write(label, x+8, top+2, width-16, size=11, lines=1, color=BLUE)
            top += 23
            for item in rows:
                write(item['title'], x+8, top, width-16, size=11, lines=1, url=item.get('url'))
                write(item['detail'], x+8, top+15, width-16, size=10.5, lines=1)
                write(item['meta'], x+8, top+30, width-16, size=8, lines=1, color=MUTED)
                top += 48
    canvas.showPage()

    if separate_focus:
        header('今日关注' if digest['kind']=='morning' else '下一交易日关注', 3)
        left_groups = [('关注事项', 'watchpoints'), ('反推复核', 'reviews')]
        right_groups = [('组合表现', 'portfolios'), ('行业强弱', 'sectors')]
        if not any(digest.get(key) for _, key in left_groups):
            left_groups = [('行业强弱', 'sectors')]
            right_groups = [('组合表现', 'portfolios')]
        for x, groups in [(32, left_groups), (492, right_groups)]:
            top=87
            for label, key in groups:
                rows=digest.get(key) or []
                if not rows:
                    continue
                rect(x, top, 436, 21, PALE)
                write(label, x+8, top+2, 420, size=12, lines=1, color=BLUE)
                top+=24
                for item in rows:
                    write(item['title'], x+8, top, 420, size=12, lines=1, url=item.get('url'))
                    write(item['detail'], x+8, top+17, 420, size=11, lines=2)
                    write(item['meta'], x+8, top+46, 420, size=8, lines=1, color=MUTED)
                    top+=60
        canvas.showPage()
    canvas.save()
