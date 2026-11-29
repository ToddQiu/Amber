"""Dense, two or three page briefings using the same frozen digest as the UI."""
from datetime import datetime
from zoneinfo import ZoneInfo
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

PAGE_SIZE = (960, 540)
INK, BLUE, MUTED, PALE, LINE = [colors.HexColor(s) for s in
    ('#243247', '#285bb3', '#657187', '#eef3fc', '#dce4f1')]


def render_digest_pdf(record, destination, fonts, text):
    from .briefing_digest import build_digest
    from .briefing_pdf import _linked
    digest = build_digest(record['report'])
    face = fonts[0][0]
    canvas = Canvas(str(destination), pagesize=PAGE_SIZE)
    canvas.setTitle(digest['title'])
    canvas.setAuthor('STock')
    focus_count = sum(len(digest[key]) for key in ('watchpoints', 'portfolios', 'sectors'))
    separate_focus = focus_count > 6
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
    header(('隔夜驱动与今日关注' if digest['kind']=='morning' else '今日驱动与后续关注') if combined
           else ('隔夜关键驱动' if digest['kind']=='morning' else '今日关键驱动'), 2)
    event_width = 550 if combined else 845
    if not digest['events']:
        write('本期没有筛选到符合时间窗口的重大事件。', 32, 110, 896, size=15)
    for i, item in enumerate(digest['events'][:5]):
        top = 87+i*82
        write(f'{i+1:02d}', 32, top+1, 30, size=18, lines=1, color=BLUE)
        height = write(item['title'], 75, top, event_width, size=14, lines=2, url=item.get('url'))
        detail_height = 0
        if item['detail'] and item['detail'] != item['title']:
            detail_height = write(item['detail'], 75, top+height+2, event_width, size=12, lines=2)
        write(item['meta'], 75, top+height+detail_height+3, event_width, size=9, lines=1, color=MUTED)
        rule(top+80, 75, event_width)
    if combined:
        top = 87
        for label, key in [('今日关注' if digest['kind']=='morning' else '后续关注', 'watchpoints'),
                           ('组合表现', 'portfolios'), ('行业强弱', 'sectors')]:
            rows = digest[key]
            if not rows:
                continue
            rect(650, top, 278, 22, PALE)
            write(label, 658, top+3, 262, size=12, lines=1, color=BLUE)
            top += 26
            for item in rows:
                write(item['title'], 658, top, 262, size=12, lines=1, url=item.get('url'))
                write(item['detail'], 658, top+17, 262, size=11, lines=1)
                write(item['meta'], 658, top+33, 262, size=8, lines=1, color=MUTED)
                top += 52
    canvas.showPage()

    if separate_focus:
        header('今日关注' if digest['kind']=='morning' else '下一交易日关注', 3)
        write('关注事项', 32, 87, 430, size=16, lines=1, color=BLUE)
        for i, item in enumerate(digest['watchpoints'][:4]):
            top=118+i*93
            height=write(item['title'], 32, top, 426, size=14, lines=2, url=item.get('url'))
            write(item['detail'], 32, top+height+3, 426, size=12, lines=2)
            write(item['meta'], 32, top+74, 426, size=9, lines=1, color=MUTED)
            rule(top+88, 32, 426)
        if not digest['watchpoints']:
            write('本期暂无明确的后续日程或验证条件。', 32, 118, 426, size=13, color=MUTED)
        top=87
        for label, key in [('组合表现', 'portfolios'), ('行业强弱', 'sectors')]:
            rows=digest[key]
            if not rows:
                continue
            write(label, 492, top, 436, size=16, lines=1, color=BLUE)
            top+=30
            for item in rows:
                height=write(item['title'], 492, top, 436, size=13, lines=1, url=item.get('url'))
                write(item['detail'], 492, top+height+2, 436, size=12, lines=1)
                write(item['meta'], 492, top+36, 436, size=8, lines=1, color=MUTED)
                top+=54
            top+=6
        canvas.showPage()
    canvas.save()
