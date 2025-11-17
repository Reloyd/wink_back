# app/parsing/splitter_adapter.py
from app.parsing.splitter import split_scenes, extract_headers_from_scenes

def split_to_scenes_structured(text: str):
    scenes = split_scenes(text)
    headers = extract_headers_from_scenes(scenes)

    result = []
    for idx, (scene_text, header) in enumerate(zip(scenes, headers), start=1):
        result.append(
            {
                "index": idx,
                "header": header,
                "text": scene_text,
            }
        )
    return result
