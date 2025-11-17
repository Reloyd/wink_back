# worker.py
import time
from contextlib import contextmanager

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.db import models, crud
from app.services.script_pipeline import process_script_in_db
from app.services.report import generate_report_for_script


@contextmanager
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def fetch_next_script(db: Session) -> models.Script | None:
    """
    Берём один скрипт со статусом 'new'.
    Для простоты без FOR UPDATE SKIP LOCKED, потому что у нас один воркер.
    Если потом будет несколько воркеров, добавим более аккуратную блокировку.
    """
    script = (
        db.query(models.Script)
        .filter(models.Script.status == "new")
        .order_by(models.Script.uploaded_at)
        .first()
    )
    return script


def process_one_script(db: Session, script: models.Script):
    print(f"Processing script {script.script_id}...")

    script.status = "processing"
    db.commit()
    db.refresh(script)

    try:
        process_script_in_db(db, script)
        script.status = "done"
        db.commit()
        db.refresh(script)

        report_path = generate_report_for_script(db, script)
        print(
            f"Script {script.script_id} processed, age={script.age_category}, "
            f"report={report_path}"
        )

    except Exception as e:
        print(f"Error processing script {script.script_id}: {e}")
        crud.mark_script_error(db, script, str(e))


def worker_loop(poll_interval: float = 2.0):
    print("Worker started. Polling for new scripts...")
    while True:
        with get_db() as db:
            script = fetch_next_script(db)
            if script is None:
                # ничего нет — немного подождать
                time.sleep(poll_interval)
            else:
                process_one_script(db, script)


if __name__ == "__main__":
    worker_loop()
