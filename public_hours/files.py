from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from .excel import check_files


def pdf_from_text(path, target):
    data = path.read_bytes()
    try:
        s = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        s = data.decode("gb18030")
    if not s.strip():
        raise ValueError("摘录为空")
    font = "STSong-Light"
    pdfmetrics.registerFont(UnicodeCIDFont(font))
    pdf = Canvas(str(target), pagesize=(595, 842))
    y = 785
    for line in s.expandtabs(4).splitlines():
        while True:
            if y < 50:
                pdf.showPage()
                y = 785
            pdf.setFont(font, 11)
            n = 0
            while (
                n < len(line) and pdfmetrics.stringWidth(line[: n + 1], font, 11) < 490
            ):
                n += 1
            pdf.drawString(52, y, line[:n])
            y -= 17
            line = line[n:]
            if not line:
                break
    pdf.save()


def prepare_files(record, folder):
    out = []
    root = Path(folder) / str(record.row)
    root.mkdir(exist_ok=True)
    for p in record.files:
        if p.suffix.lower() == ".txt":
            target = root / p.with_suffix(".pdf").name
            pdf_from_text(p, target)
            p = target
        out.append(p)
    check_files(out)
    return out
