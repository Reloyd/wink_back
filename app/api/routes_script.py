# app/api/routes_script.py
import os
from pathlib import Path
from typing import Annotated
from collections import defaultdict

from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException
from fastapi.responses import FileResponse
from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.db import crud, models
from app.api.schemas import (
    ScriptUploadResponse,
    ScriptAnalysisResponse,
    CategoryAnalysis,
    Occurrence,
    ScriptReportResponse,
)
from app.services.script_pipeline import process_script_in_db
from app.services.report import get_report_path
from app.services.recommendations import auto_recommendation, auto_justification


router = APIRouter(prefix="/script", tags=["script"])

BASE_DIR = Path(__file__).resolve().parents[2]
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# --- POST /script/upload ---
@router.post("/upload", response_model=ScriptUploadResponse)
async def upload_script(
    title: Annotated[str, Form(...)],
    file: Annotated[UploadFile, File(...)],
    db: Session = Depends(get_db),
):
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in [".pdf", ".docx", ".txt"]:
        raise HTTPException(status_code=400, detail="Unsupported file type")

    saved_path = UPLOAD_DIR / file.filename
    contents = await file.read()
    saved_path.write_bytes(contents)

    script = crud.get_script_by_file_path(db, str(saved_path))
    if script is None:
        script = crud.create_script(
            db,
            title=title or file.filename,
            file_path=str(saved_path),
            file_type=ext.lstrip("."),
        )
    else:
        if script.status == "done":
            return ScriptUploadResponse(
                script_id=script.script_id,
                title=script.title,
                rating=script.age_category,
                processed=script.processed,
                status=script.status,
            )

    return ScriptUploadResponse(
        script_id=script.script_id,
        title=script.title,
        rating=script.age_category,
        processed=script.processed,
        status=script.status,
    )

CATEGORY_LABELS = {
    "violence": "Насилие",
    "sexual": "Сексуальный контент",
    "profanity": "Лексика",
    "alcohol_drugs": "Алкоголь и наркотики",
    "scary": "Страшный контент",
}

SEVERITY_ORDER = ["None", "Mild", "Moderate", "Severe"]


@router.get("/{script_id}/analysis", response_model=ScriptAnalysisResponse)
def get_script_analysis(script_id: int, db: Session = Depends(get_db)):
    script = (
        db.query(models.Script)
        .filter(models.Script.script_id == script_id)
        .first()
    )
    if not script:
        raise HTTPException(status_code=404, detail="Script not found")

    # пока анализ не закончен — отдаём пустые категории
    if script.status in ("new", "processing"):
        return ScriptAnalysisResponse(
            script_id=script_id,
            title=script.title,
            rating=None,
            status=script.status,
            categories=[],
        )

    # в случае ошибки тоже без категорий
    if script.status == "error":
        return ScriptAnalysisResponse(
            script_id=script_id,
            title=script.title,
            rating=None,
            status=script.status,
            categories=[],
        )

    # status == 'done': загружаем все violations + сцены
    violations = (
        db.query(models.Violation, models.Scene)
        .join(models.Scene, models.Violation.scene_id == models.Scene.scene_id)
        .filter(models.Scene.script_id == script_id)
        .order_by(models.Scene.scene_number)
        .all()
    )

    if not violations:
        # скрипт обработан, но нарушений нет
        return ScriptAnalysisResponse(
            script_id=script_id,
            title=script.title,
            rating=script.age_category,
            status=script.status,
            categories=[],
        )

    # сгруппируем по категории
    grouped: dict[str, list[tuple[models.Violation, models.Scene]]] = defaultdict(list)
    violation_ids: list[int] = []
    for v, scene in violations:
        grouped[v.category].append((v, scene))
        violation_ids.append(v.violation_id)

    # заранее достанем feedback по всем нарушениям
    feedback_map = crud.get_feedback_for_violations(db, violation_ids)

    total_occ = sum(len(vs) for vs in grouped.values()) or 1

    categories_out: list[CategoryAnalysis] = []
    cat_id = 1
    occ_id = 1

    # идём по фиксированному набору категорий, чтобы вернуть все
    for cat, label in CATEGORY_LABELS.items():
        vs = grouped.get(cat, [])

        if vs:
            severities = [v.severity for v, _ in vs]
            max_sev = max(severities, key=lambda s: SEVERITY_ORDER.index(s))
            occ_count = len(vs)
            perc = round(occ_count * 100 / total_occ, 2)
        else:
            max_sev = "None"
            occ_count = 0
            perc = 0.0

        occ_list: list[Occurrence] = []

        for v, scene in vs:
            # достанем уже сохранённый feedback (если есть)
            fb_items = feedback_map.get(v.violation_id, [])
            rec_text = None
            just_text = None
            for fb in fb_items:
                if fb.type == "recommendation" and not rec_text:
                    rec_text = fb.comment
                elif fb.type == "justification" and not just_text:
                    just_text = fb.comment

            # если нет — генерируем и сохраняем
            if rec_text is None:
                rec_text = auto_recommendation(v.category, v.severity)
                crud.create_feedback(db, v.violation_id, "recommendation", rec_text)
            if just_text is None:
                just_text = auto_justification(v.category, v.severity)
                crud.create_feedback(db, v.violation_id, "justification", just_text)

            occ_list.append(
                Occurrence(
                    id=occ_id,
                    category_id=cat_id,
                    severity=v.severity,
                    description=v.scene_fragment or "",
                    scene_number=scene.scene_number,
                    recommendation=rec_text,
                    justification=just_text,
                )
            )
            occ_id += 1

        categories_out.append(
            CategoryAnalysis(
                id=cat_id,
                type=cat,
                label=label,
                severity=max_sev,
                occurrences_count=occ_count,
                percentage=perc,
                occurrences=occ_list,
            )
        )
        cat_id += 1

    return ScriptAnalysisResponse(
        script_id=script_id,
        title=script.title,
        rating=script.age_category,
        status=script.status,
        categories=categories_out,
    )

@router.get("/list", response_model=list[ScriptUploadResponse])
def list_scripts(db: Session = Depends(get_db)):
    scripts = db.query(models.Script).order_by(models.Script.uploaded_at.desc()).all()
    return [
        ScriptUploadResponse(
            script_id=s.script_id,
            title=s.title,
            rating=s.age_category,
            processed=s.processed,
            status=s.status,
        )
        for s in scripts
    ]

@router.get("/{script_id}/report")
def get_script_report(script_id: int, db: Session = Depends(get_db)):
    script = (
        db.query(models.Script)
        .filter(models.Script.script_id == script_id)
        .first()
    )
    if not script:
        raise HTTPException(status_code=404, detail="Script not found")

    if script.status != "done":
        raise HTTPException(status_code=400, detail="Report not ready yet")

    report_path = get_report_path(script_id)
    if not report_path.exists():
        raise HTTPException(status_code=404, detail="Report file not found")

    return FileResponse(
        path=report_path,
        filename=report_path.name,
        media_type="application/pdf",
    ) 
