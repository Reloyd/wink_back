# test_pipeline_db.py
import os

from app.db.session import SessionLocal
from app.db import models, crud
from app.services.script_pipeline import process_script_in_db


if __name__ == "__main__":
    path = "fisher2.docx"  # укажи реальный путь
    file_type = "pdf"  # или "docx"
    original_name = os.path.basename(path)
    db = SessionLocal()
    try:
        # 1. создаём Script
        script = crud.get_script_by_file_path(db, file_path=path)
        if script is None:
            script = crud.create_script(
                db,
                title=original_name,
                file_path=path,
                file_type=file_type,
            )
            print("Created new Script id:", script.script_id)
        else:
            print("Reusing existing Script id:", script.script_id)

        # 2. прогоняем через пайплайн
        global_age, scenes_count = process_script_in_db(db, script)

        print("Script id:", script.script_id)
        print("Global age:", global_age)
        print("Scenes in DB:", scenes_count)

        # 3. проверяем, что в БД реально есть сцены и нарушения
        scenes = (
            db.query(models.Scene)
            .filter(models.Scene.script_id == script.script_id)
            .order_by(models.Scene.scene_number)
            .all()
        )
        print("Scenes fetched from DB:", len(scenes))

        violations_count = (
            db.query(models.Violation)
            .join(models.Scene)
            .filter(models.Scene.script_id == script.script_id)
            .count()
        )
        print("Violations in DB:", violations_count)
    finally:
        db.close()
