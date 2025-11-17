# app/services/script_pipeline.py
from sqlalchemy.orm import Session

from app.parsing.reader import read_script
from app.parsing.splitter_adapter import split_to_scenes_structured
from app.ml.model import analyze_scene, age_from_scene, legal_overrides, aggregate_rating
from app.db import crud, models


def process_script_in_db(db: Session, script: models.Script):
    """
    Полный проход: читаем файл script.file_path, разбиваем на сцены,
    анализируем каждую сцену, пишем сцены/нарушения в БД и обновляем age_category.
    Возвращает итоговый возрастной рейтинг и количество сцен.
    """
    raw_text = read_script(script.file_path)

    scenes_struct = split_to_scenes_structured(raw_text)

    scene_levels: list[str] = []

    for s in scenes_struct:
        # создаём сцену в БД
        db_scene = crud.create_scene(
            db,
            script_id=script.script_id,
            scene_number=s["index"],
            title=s["header"],
            text=s["text"],
        )

        # анализируем сцену
        per_class = analyze_scene(db_scene.text)
        scene_age = age_from_scene(per_class)
        override = legal_overrides(db_scene.text)
        if override:
            order = ["0+", "6+", "12+", "16+", "18+"]
            if order.index(override["min_age"]) > order.index(scene_age):
                scene_age = override["min_age"]

        scene_levels.append(scene_age)

        print(f"Scene {db_scene.scene_number}:")
        for cat, data in per_class.items():
            print("  ", cat, "severity=", data["severity"], "episodes=", len(data["episodes"]))

        ML_EPISODE_THRESHOLD = 0.7  # подбери по ощущениям

        for cat, data in per_class.items():
            # 1) keyword-эпизоды
            if data["episodes"]:
                for ep in data["episodes"]:
                    frag = ep.get("snippet") or db_scene.text
                    crud.create_violation(
                        db,
                        scene_id=db_scene.scene_id,
                        category=cat,
                        scene_fragment=frag,
                        severity=data["severity"],
                        probability=data["final_proba"],
                    )
            # 2) fallback для чисто ML-эпизодов
            elif data["episode_max"] >= ML_EPISODE_THRESHOLD and data["severity"] != "None":
                frag = db_scene.text[:500]  # простой вариант: начало сцены
                crud.create_violation(
                    db,
                    scene_id=db_scene.scene_id,
                    category=cat,
                    scene_fragment=frag,
                    severity=data["severity"],
                    probability=data["final_proba"],
                )

    global_age = aggregate_rating(scene_levels)
    crud.update_script_after_processing(db, script, age_category=global_age)

    return global_age, len(scenes_struct)
