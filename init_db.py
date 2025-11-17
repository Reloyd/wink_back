# init_db.py
from app.db.session import engine, SessionLocal, Base
from app.db import models

def init():
    # создаём таблицы
    Base.metadata.create_all(bind=engine)

    # простой smoke-тест записи/чтения
    db = SessionLocal()
    try:
        script = models.Script(
            title="Test script",
            file_path="tests/test_script.txt",
            file_type="txt",
        )
        db.add(script)
        db.commit()
        db.refresh(script)
        print("Created script with id:", script.script_id)

        # читаем обратно
        got = db.query(models.Script).filter_by(script_id=script.script_id).first()
        print("Fetched script title:", got.title)
    finally:
        db.close()


if __name__ == "__main__":
    init()
