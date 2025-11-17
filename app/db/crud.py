# app/db/crud.py
from datetime import datetime
from sqlalchemy.orm import Session

from app.db import models


# --- Script ---

def create_script(db: Session, *, title: str | None, file_path: str, file_type: str) -> models.Script:
    script = models.Script(
        title=title,
        file_path=file_path,
        file_type=file_type,
        uploaded_at=datetime.utcnow(),
        last_updated_at=datetime.utcnow(),
        processed=False,
        age_category=None,
        status="new",
    )
    db.add(script)
    db.commit()
    db.refresh(script)
    return script


def update_script_after_processing(
    db: Session,
    script: models.Script,
    *,
    age_category: str,
) -> models.Script:
    script.age_category = age_category
    script.processed = True
    script.status = "done"
    script.last_updated_at = datetime.utcnow()
    db.commit()
    db.refresh(script)
    return script


# --- Scene ---

def create_scene(
    db: Session,
    *,
    script_id: int,
    scene_number: int,
    title: str | None,
    text: str,
) -> models.Scene:
    scene = models.Scene(
        script_id=script_id,
        scene_number=scene_number,
        title=title,
        text=text,
    )
    db.add(scene)
    db.commit()
    db.refresh(scene)
    return scene


# --- Violation ---

def create_violation(
    db: Session,
    *,
    scene_id: int,
    category: str,
    scene_fragment: str,
    severity: str,
    probability: float | None,
) -> models.Violation:
    v = models.Violation(
        scene_id=scene_id,
        category=category,
        scene_fragment=scene_fragment,
        severity=severity,
        probability=probability,
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return v

def get_script_by_file_path(db: Session, file_path: str) -> models.Script | None:
    return (
        db.query(models.Script)
        .filter(models.Script.file_path == file_path)
        .first()
    )

def mark_script_error(db: Session, script: models.Script, error_message: str | None = None):
    script.status = "error"
    script.last_updated_at = datetime.utcnow()
    db.commit()
    db.refresh(script)
    # по желанию можно завести отдельное поле для error_message
    return script

def get_feedback_for_violations(
    db: Session, violation_ids: list[int]
) -> dict[int, list[models.Feedback]]:
    if not violation_ids:
        return {}
    rows = (
        db.query(models.Feedback)
        .filter(models.Feedback.violation_id.in_(violation_ids))
        .all()
    )
    result: dict[int, list[models.Feedback]] = {}
    for fb in rows:
        result.setdefault(fb.violation_id, []).append(fb)
    return result


def create_feedback(
    db: Session, violation_id: int, fb_type: str, comment: str
) -> models.Feedback:
    fb = models.Feedback(
        violation_id=violation_id,
        type=fb_type,
        comment=comment,
    )
    db.add(fb)
    db.commit()
    db.refresh(fb)
    return fb