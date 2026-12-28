"""Snapshot chosen charts once so on-screen, Markdown and PDF reports agree."""

from datetime import datetime, timedelta, timezone
from calendar import monthrange
from io import BytesIO
from pathlib import Path
import os
from .store import uid, now, Failure

CN = timezone(timedelta(hours=8))


def next_report(plan, stamp):
    current = datetime.fromtimestamp(stamp, CN)
    result = current.replace(hour=plan["hour"], minute=0, second=0, microsecond=0)
    if plan["cycle"] == "每周":
        result += timedelta(days=(plan["day"] - 1 - current.weekday()) % 7)
        if result <= current:
            result += timedelta(days=7)
    elif plan["cycle"] == "每月":
        result = result.replace(day=min(monthrange(result.year, result.month)[1], plan["day"]))
        if result <= current:
            result = (result.replace(day=28) + timedelta(days=4)).replace(day=1)
            result = result.replace(day=min(monthrange(result.year, result.month)[1], plan["day"]))
    elif result <= current:
        result += timedelta(days=1)
    return result.timestamp()


def snapshot(s, automatic=False):
    sections = []
    for k in s["charts"]:
        result = s["results"].get(k)
        if result and not result.get("outdated"):
            sections.append(
                dict(
                    title=result["title"],
                    summary=result["summary"][:650],
                    chart=result["chart"],
                    at=result.get("at", now()),
                    headers=result["headers"],
                    rows=result["rows"][:30],
                    total=len(result["rows"]),
                )
            )
    if not sections:
        if automatic:
            return
        raise Failure(422, "看板还没有分析结果。请先完成一项分析并选入看板。")
    s["reports"].insert(
        0, dict(id=uid(), at=now(), sections=sections, automatic=automatic, example=s["example"])
    )
    del s["reports"][30:]


def heading(doc):
    return ("示例 · " if doc["example"] else "") + "市场洞察报告"


def stamp(iso):
    return datetime.fromisoformat(iso).astimezone(CN).strftime("%Y-%m-%d %H:%M")


def markdown(doc):
    def clean(s):
        return (
            str(s)
            .replace("\\", "\\\\")
            .replace("|", "\\|")
            .replace("\n", " ")
            .replace("\r", " ")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("[", "\\[")
        )

    lines = ["# " + heading(doc), "", "生成时间 " + stamp(doc["at"]) + "（北京时间）"]
    for section in doc["sections"]:
        lines += [
            "",
            "## " + clean(section["title"]),
            "",
            "数据更新于 " + stamp(section["at"]),
            "",
            clean(section["summary"]),
            "",
        ]
        rows = [section["headers"], ["---"] * len(section["headers"]), *section["rows"]]
        lines += ["| " + " | ".join(clean(v) for v in r) + " |" for r in rows]
        if section.get("total", 0) > len(section["rows"]):
            lines += ["", f"报告摘录前 {len(section['rows'])} 条，共 {section['total']} 条。"]
    return ("\n".join(lines) + "\n").encode("utf-8")


def pdf(doc):
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader

    folder = (
        os.environ.get("AIEC_CREATIVE_FONT_ASSETS_DIR")
        or Path(__file__).resolve().parents[3] / ".scratch/creative/fonts"
    )
    font = Path(folder) / "NotoSansCJK-Regular.ttc"
    if not font.is_file():
        raise Failure(503, "报告字体未安装，请检查服务配置。")
    styles = {n: ImageFont.truetype(str(font), n, index=2) for n in (24, 28, 38, 50)}
    out = BytesIO()
    pdf = Canvas(out, pagesize=A4)
    pdf.setTitle(heading(doc))
    pages = []
    for s in doc["sections"]:
        chart = s["chart"]
        count = len(chart["values"]) if chart else 0
        size = 8 if chart and s["headers"][:1] in (["主题"], ["痛点"], ["评估维度"], ["热词"]) else 12
        for start in range(0, max(1, count), size):
            pages.append((s, start, count, size))
    for index, (s, start, count, size) in enumerate(pages, 1):
        page = Image.new("RGB", (1240, 1754), "white")
        pen = ImageDraw.Draw(page)

        def write(x, y, value, size=28, color="#192f42", width=1060):
            value = str(value).replace("\n", " ").replace("\r", " ")[:160]
            f = styles[size]
            if pen.textlength(value, font=f) > width:
                while value and pen.textlength(value + "…", font=f) > width:
                    value = value[:-1]
                value += "…"
            pen.text((x, y), value, font=f, fill=color)

        write(85, 70, heading(doc), 50)
        write(85, 159, "生成时间 " + stamp(doc["at"]) + "     数据更新时间 " + stamp(s["at"]), 24, "#586e81")
        pen.line((85, 230, 1155, 230), fill="#007f78", width=4)
        write(85, 272, s["title"], 38)
        for i in range(5):
            part = s["summary"][i * 32 : (i + 1) * 32]
            write(85, 350 + i * 46, part + ("…" if i == 4 and len(s["summary"]) > 160 else ""))
        chart = s["chart"]
        if chart:
            high = max(1, max(chart["values"]))
            for i, (label, val) in enumerate(
                zip(chart["labels"][start : start + size], chart["values"][start : start + size])
            ):
                y = 622 + i * (119 if size == 8 else 76)
                if size == 8 and start + i < len(s["rows"]):
                    row = s["rows"][start + i]
                    if s["headers"][0] == "主题":
                        label = row[2] + " · " + label
                    detail = row[2] if s["headers"][0] == "痛点" else row[-1]
                    write(85, y + 44, detail, 24, "#506779")
                write(85, y, label, 24, width=290)
                pen.rounded_rectangle((390, y + 5, 390 + max(1, 520 * val / high), y + 32), 5, fill="#05847a")
                write(930, y, str(val) + chart["unit"], 24, width=220)
        else:
            rows = [s["headers"], *s["rows"][:11]]
            for i, row in enumerate(rows):
                for j, value in enumerate(row):
                    w = 1060 // len(row)
                    write(85 + j * w, 622 + i * 76, value, 24, width=w - 10)
        label = f"图表第 {start + 1} – {min(start + size, count)} 项" if count else "数据摘要"
        write(
            85,
            1646,
            f"AI 电商智能体   /   {index}   ·   {label}   ·   {index}/{len(pages)} 页",
            24,
            "#54677b",
        )
        pdf.drawImage(ImageReader(page), 0, 0, *A4)
        pdf.showPage()
    pdf.save()
    return out.getvalue()
