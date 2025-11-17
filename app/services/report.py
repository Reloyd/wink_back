# app/services/report.py
from pathlib import Path
from datetime import datetime
from collections import Counter

from sqlalchemy.orm import Session
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.enums import TA_LEFT
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable
from reportlab.lib import colors

from app.db import models, crud
from app.services.recommendations import auto_recommendation, auto_justification

BASE_DIR = Path(__file__).resolve().parents[2]
REPORTS_DIR = BASE_DIR / "reports"
REPORTS_DIR.mkdir(exist_ok=True)

# регистрируем TTF-шрифт с кириллицей
FONTS_DIR = BASE_DIR / "fonts"
FONT_PATH = FONTS_DIR / "DejaVuSans.ttf"  # имя подставь своё, если другое

pdfmetrics.registerFont(TTFont("DejaVuSans", str(FONT_PATH)))

class CategoryBarChart(Flowable):
    def __init__(self, cat_stats, width=160*mm, bar_height=6*mm, v_spacing=6*mm):
        super().__init__()
        self.cat_stats = cat_stats
        self.width = width
        self.bar_height = bar_height
        self.v_spacing = v_spacing
        # на каждую категорию две "строки": подпись + бар
        self.height = len(cat_stats) * (bar_height + v_spacing * 2) + 5 * mm

    def draw(self):
        max_count = max(c for _, _, c, _ in self.cat_stats) or 1
        canvas = self.canv
        x0 = 0

        # начнем от верхнего края
        y = self.height - self.v_spacing - self.bar_height

        canvas.setFont("DejaVuSans", 9)

        for cat, label, count, perc in self.cat_stats:
            # 1) подпись категории чуть выше бара
            label_y = y + self.bar_height + 2  # +2 пункта над баром
            canvas.setFillColor(colors.black)
            canvas.drawString(x0, label_y, label)

            # 2) бар
            bar_w = (count / max_count) * self.width
            canvas.setFillColor(colors.darkblue)
            canvas.rect(
                x0,
                y,
                bar_w,
                self.bar_height,
                stroke=0,
                fill=1,
            )

            # 3) текст со значением справа, по центру бара по вертикали
            canvas.setFillColor(colors.black)
            value_text = f"{count} ({perc:.1f}%)"
            text_y = y + self.bar_height / 2 - 3  # примерно центр
            canvas.drawString(x0 + bar_w + 4*mm, text_y, value_text)

            # смещаемся вниз для следующей категории
            y -= (self.bar_height + self.v_spacing * 2)

def get_report_path(script_id: int) -> Path:
    return REPORTS_DIR / f"script_{script_id}.pdf"


def generate_report_for_script(db: Session, script: models.Script) -> Path:
    report_path = get_report_path(script.script_id)

    scenes = (
        db.query(models.Scene)
        .filter(models.Scene.script_id == script.script_id)
        .order_by(models.Scene.scene_number)
        .all()
    )
    violations = (
        db.query(models.Violation, models.Scene)
        .join(models.Scene, models.Violation.scene_id == models.Scene.scene_id)
        .filter(models.Scene.script_id == script.script_id)
        .order_by(models.Scene.scene_number)
        .all()
    )

    violation_ids = [v.violation_id for v, _ in violations]
    feedback_map = crud.get_feedback_for_violations(db, violation_ids)

    cat_counts = Counter()
    for v, _ in violations:
        cat_counts[v.category] += 1

    total_violations = sum(cat_counts.values()) or 1  # чтобы не делить на 0

    # сделаем детерминированный порядок
    CATEGORY_LABELS = {
        "violence": "Насилие",
        "sexual": "Сексуальный контент",
        "profanity": "Лексика",
        "alcohol_drugs": "Алкоголь и наркотики",
        "scary": "Страшный контент",
    }

    cat_stats = []
    for cat, label in CATEGORY_LABELS.items():
        count = cat_counts.get(cat, 0)
        if count == 0:
            continue
        perc = count * 100 / total_violations
        cat_stats.append((cat, label, count, perc))

    # --- агрегаты по severity ---
    sev_counts = Counter()
    for v, _ in violations:
        if v.severity:
            sev_counts[v.severity] += 1

    # фиксированный порядок степеней
    SEVERITY_ORDER = ["Mild", "Moderate", "Severe"]
    sev_stats = []
    total_sev = sum(sev_counts[s] for s in SEVERITY_ORDER) or 1
    for sev in SEVERITY_ORDER:
        count = sev_counts.get(sev, 0)
        if count == 0:
            continue
        perc = count * 100 / total_sev
        # label на русском
        label = {
            "Mild": "Легкие",
            "Moderate": "Умеренные",
            "Severe": "Тяжелые",
        }[sev]
        sev_stats.append((sev, label, count, perc))

    styles = getSampleStyleSheet()

    # базовый стиль с нашим шрифтом
    normal = ParagraphStyle(
        "NormalRus",
        parent=styles["Normal"],
        fontName="DejaVuSans",
        fontSize=11,
        leading=14,
    )

    title_style = ParagraphStyle(
        "TitleRus",
        parent=styles["Title"],
        fontName="DejaVuSans",
        fontSize=18,
        leading=22,
        alignment=TA_LEFT,
    )

    h2_style = ParagraphStyle(
        "H2Rus",
        parent=styles["Heading2"],
        fontName="DejaVuSans",
        fontSize=14,
        leading=18,
        alignment=TA_LEFT,
    )

    small_style = ParagraphStyle(
        "SmallRus",
        parent=normal,
        fontSize=9,
        leading=11,
    )

    story = []

    story.append(Paragraph(f"Отчет по сценарию #{script.script_id}", title_style))
    story.append(Spacer(1, 4 * mm))

    meta_lines = [
        f"<b>Название:</b> {script.title or ''}",
        f"<b>Возрастной рейтинг:</b> {script.age_category or 'N/A'}",
        f"<b>Количество сцен:</b> {len(scenes)}",
        f"<b>Дата отчета:</b> {datetime.utcnow().isoformat()} UTC",
    ]
    for line in meta_lines:
        story.append(Paragraph(line, normal))
    story.append(Spacer(1, 6 * mm))

    if cat_stats:
        story.append(Paragraph("Сводка нарушений по категориям", h2_style))
        story.append(Spacer(1, 2 * mm))
        story.append(CategoryBarChart(cat_stats))
        story.append(Spacer(1, 6 * mm))

    if sev_stats:
        story.append(Paragraph("Распределение по степени тяжести", h2_style))
        story.append(Spacer(1, 2 * mm))
        story.append(CategoryBarChart(sev_stats))
        story.append(Spacer(1, 6 * mm))

    story.append(Paragraph("Нарушения по сценам", h2_style))
    story.append(Spacer(1, 3 * mm))

    if not violations:
        story.append(Paragraph("Нарушений не обнаружено.", normal))
    else:
        current_scene_id = None
        for v, scene in violations:
            if current_scene_id != scene.scene_id:
                current_scene_id = scene.scene_id
                story.append(Spacer(1, 2 * mm))
                story.append(
                    Paragraph(
                        f"<b>Сцена {scene.scene_number}:</b> {scene.title or ''}",
                        normal,
                    )
                )

            frag = (v.scene_fragment or "").strip()
            if len(frag) > 500:
                frag = frag[:500] + "..."

            story.append(Spacer(1, 1 * mm))
            story.append(Paragraph(f"Категория: {v.category}", normal))
            story.append(Paragraph(f"<b>Степень:</b> {v.severity}", normal))
            if v.probability is not None:
                story.append(
                    Paragraph(f"Вероятность: {v.probability:.3f}", small_style)
                )
            story.append(Paragraph("Фрагмент:", normal))
            story.append(Paragraph(frag, small_style))

            # --- новые блоки: рекомендации и причины ---
            fb_items = feedback_map.get(v.violation_id, [])
            rec_text = None
            just_text = None
            for fb in fb_items:
                if fb.type == "recommendation" and not rec_text:
                    rec_text = fb.comment
                elif fb.type == "justification" and not just_text:
                    just_text = fb.comment

            if rec_text is None:
                rec_text = auto_recommendation(v.category, v.severity)
            if just_text is None:
                just_text = auto_justification(v.category, v.severity)

            # если вдруг по какой-то причине фидбэка нет (старые данные) —
            # можно оставить эти блоки пустыми или подставить дефолтные тексты
            if rec_text:
                story.append(
                    Paragraph(f"<b>Рекомендация:</b> {rec_text}", small_style)
                )
            if just_text:
                story.append(
                    Paragraph(
                        f"<b>Причина повышения рейтинга:</b> {just_text}",
                        small_style,
                    )
                )

            story.append(Spacer(1, 2 * mm))

    doc = SimpleDocTemplate(
        str(report_path),
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
        title=f"Script #{script.script_id} report",
    )
    doc.build(story)

    return report_path
