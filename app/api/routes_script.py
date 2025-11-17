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
        # если сценарий уже есть, можно сбросить статус и processed, если хочешь переанализировать
        script.status = "new"
        script.processed = False
        script.age_category = None
        db.commit()
        db.refresh(script)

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
    script = db.query(models.Script).filter(models.Script.script_id == script_id).first()
    if not script:
        raise HTTPException(status_code=404, detail="Script not found")

    if script.status in ("new", "processing"):
        return ScriptAnalysisResponse(
            script_id=script_id,
            title=script.title,
            rating=None,
            status=script.status,
            categories=[],
        )

    if script.status == "error":
        # можно отдать rating=None и пустые категории или специальное сообщение
        return ScriptAnalysisResponse(
            script_id=script_id,
            title=script.title,
            rating=None,
            status=script.status,
            categories=[],
        )

    violations = (
        db.query(models.Violation, models.Scene)
        .join(models.Scene, models.Violation.scene_id == models.Scene.scene_id)
        .filter(models.Scene.script_id == script_id)
        .all()
    )

    if not violations:
        # анализ завершен, но нарушений нет
        return ScriptAnalysisResponse(
            script_id=script_id,
            title=script.title,
            rating=script.age_category,
            status=script.status,
            categories=[],
        )

    # группируем по category
    grouped = defaultdict(list)
    for v, scene in violations:
        grouped[v.category].append((v, scene))

    total_occ = sum(len(vs) for vs in grouped.values())

    categories_out: list[CategoryAnalysis] = []
    cat_id = 1
    occ_id = 1

    for cat, vs in grouped.items():
        severities = [v.severity for v, _ in vs]
        # выбираем максимальную severity по категории
        max_sev = max(severities, key=lambda s: SEVERITY_ORDER.index(s))

        occ_list: list[Occurrence] = []
        for v, scene in vs:
            occ_list.append(
                Occurrence(
                    id=occ_id,
                    category_id=cat_id,
                    severity=v.severity,
                    description=v.scene_fragment,
                    scene_number=scene.scene_number,
                    recommendation=None,  # можно заполнить позже через rules.py
                )
            )
            occ_id += 1

        categories_out.append(
            CategoryAnalysis(
                id=cat_id,
                type=cat,
                label=CATEGORY_LABELS.get(cat, cat),
                severity=max_sev,
                occurrences_count=len(vs),
                percentage=round(len(vs) * 100 / total_occ, 2),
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
