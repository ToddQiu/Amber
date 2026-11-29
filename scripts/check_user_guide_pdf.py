"""Check the generated manual and create a visual contact sheet for review."""
from pathlib import Path
import json

import pdfplumber
from PIL import Image, ImageDraw, ImageOps
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "output/pdf/STock_User_Guide_0.6.1.pdf"
QA = ROOT / "docs/manual/qa"
reader = PdfReader(PDF)
texts = [page.extract_text() or "" for page in reader.pages]
assert all(len(text.strip()) > 50 for text in texts), "Blank or nearly empty page"
assert all("\ufffd" not in text for text in texts), "Replacement glyph in PDF"
all_text = "".join("".join(text.split()) for text in texts)
chapters = ["01先读这三点", "02打开与导航", "03我的资产", "04新闻", "05研究复盘", "06ETF对比",
            "07AI产业25", "08四资产", "09新闻情绪", "10前向记录", "11记忆", "12排障"]
assert all(chapter in all_text for chapter in chapters), "Chapter text lost in PDF"
assert "6400.00" in all_text and "36.00%" in all_text, "Practice example lost"
with pdfplumber.open(PDF) as document:
    assert all(0 <= char["x0"] <= char["x1"] <= page.width + 1 and -1 <= char["top"] <= char["bottom"] <= page.height + 1
               for page in document.pages for char in page.chars), "Text outside page"

pages = sorted(QA.glob("pdf-page-*.png"))
assert len(pages) == len(reader.pages), "Render every PDF page before checking"
sheet = Image.new("RGB", (1440, ((len(pages) + 3) // 4) * 520), "#e9edf3")
draw = ImageDraw.Draw(sheet)
for index, path in enumerate(pages):
    with Image.open(path) as page:
        thumbnail = ImageOps.contain(page.convert("RGB"), (340, 480))
        x, y = (index % 4) * 360 + 10, (index // 4) * 520 + 10
        sheet.paste(thumbnail, (x, y))
        draw.text((x, y + 485), f"Page {index + 1}", fill="#20252d")
sheet.save(QA / "pdf-contact.png")
report = {"pages": len(texts), "bytes": PDF.stat().st_size, "chapters": len(chapters),
          "all_pages_rendered": True, "text_in_page_bounds": True, "practice_values_present": True,
          "visual_review": "Contact sheet and full pages must still be inspected separately"}
(QA / "pdf-check.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
print(json.dumps(report, indent=2))
