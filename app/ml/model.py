# app/ml/model.py
import os
import re
import pickle
import numpy as np
import torch

from transformers import AutoTokenizer, AutoModel
from pathlib import Path 


from app.ml.normalize import normalize_headings
from app.ml.embeddings import scene_vector
from app.ml.episodes_aggregates import episode_aggregates_for_scene

# ===== Rule-based keywords =====

_THIS_DIR = Path(__file__).resolve().parent

def load_keywords(folder: str = "keywords"):
    folder_path = _THIS_DIR / folder
    cats = ["violence", "sexual", "profanity", "alcohol_drugs", "scary"]
    keywords = {}
    weights = {}

    for cat in cats:
        path = folder_path / f"{cat}.txt"
        words, w = [], {}
        if path.exists():
            with path.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if ":" in line:
                        word, weight = line.split(":", 1)
                        word = word.strip()
                        weight = float(weight.strip())
                    else:
                        word, weight = line, 1.0
                    words.append(word)
                    w[word] = weight
        keywords[cat] = words
        weights[cat] = w

    return keywords, weights


keywords, keyword_weights = load_keywords()


def find_triggers_weighted(text: str, words, weights):
    hits = []
    low = text.lower()
    total_score = 0.0

    for w in words:
        weight = weights.get(w, 1.0)
        for m in re.finditer(rf"\b{re.escape(w)}\b", low):
            start = max(0, m.start() - 25)
            end = min(len(text), m.end() + 25)
            snippet = text[start:end].replace("\n", " ")
            hits.append(
                {
                    "offset": m.start(),
                    "match": w,
                    "weight": weight,
                    "snippet": snippet,
                }
            )
            total_score += weight

    return hits, total_score


def rule_based_score(scene_text: str):
    text = scene_text[:8000]
    result = {k: 0.0 for k in keywords}
    episodes = {k: [] for k in keywords}

    for cat, words in keywords.items():
        if not words:
            continue
        trig, total = find_triggers_weighted(text, words, keyword_weights[cat])
        episodes[cat].extend(trig)
        score = min(1.0, np.log1p(total) * 0.25)
        result[cat] = score

    return result, episodes


# ===== Manual EP-features =====

EP_RE = re.compile(r"\[\s*ep\s*:\s*([^\]]+)\]", re.IGNORECASE)

MAP_KEY = {
    "v": "violence",
    "p": "profanity",
    "s": "sexual",
    "a": "alcohol_drugs",
    "sc": "scary",
}

SEV_TO_NUM = {
    "None": 0.0,
    "Mild": 0.33,
    "Moderate": 0.66,
    "Severe": 1.0,
}


def parse_ep_features(text: str):
    max_sev = {k: 0.0 for k in keywords}
    count = {k: 0 for k in keywords}

    for m in EP_RE.finditer(text):
        payload = m.group(1)
        fields = {}
        for part in [x.strip() for x in payload.split(",") if x.strip()]:
            if "=" in part:
                k, v = [t.strip() for t in part.split("=", 1)]
                fields[k.lower()] = v

        # короткие ключи v/p/s/a/sc
        for short, full in MAP_KEY.items():
            if short in fields:
                sev_val = SEV_TO_NUM.get(fields[short].title(), 0.66)
                max_sev[full] = max(max_sev[full], sev_val)
                count[full] += 1

        # формат cat=..., sev=...
        if "cat" in fields:
            full = MAP_KEY.get(fields["cat"].lower(), fields["cat"].lower())
            sev = fields.get("sev", "Moderate").title()
            sev_val = SEV_TO_NUM.get(sev, 0.66)
            if full in max_sev:
                max_sev[full] = max(max_sev[full], sev_val)
                count[full] += 1

    cats = list(keywords.keys())
    vec = [max_sev[c] for c in cats] + [count[c] for c in cats]
    return vec


# ===== ML model (ruRoberta) и rule_vec =====

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
EMB_MODEL = "ai-forever/ruRoberta-large"

tok = AutoTokenizer.from_pretrained(EMB_MODEL)
mdl = AutoModel.from_pretrained(EMB_MODEL).to(DEVICE)
mdl.eval()


def rule_vec(text: str) -> np.ndarray:
    lf = text.lower()
    counts = []
    for cat in ["violence", "sexual", "profanity", "alcohol_drugs", "scary"]:
        total = 0
        for w in keywords.get(cat, []):
            total += len(re.findall(rf"\b{re.escape(w)}\b", lf))
        counts.append(total)
    return np.array(counts, dtype=float)


# ===== Загруженные heads.pkl =====
_THIS_DIR = Path(__file__).resolve().parent
HEADS_PATH = _THIS_DIR / "heads.pkl"


if HEADS_PATH.exists():
    with HEADS_PATH.open("rb") as f:
        HEADS = pickle.load(f)
else:
    HEADS = None

print("HEADS loaded:", bool(HEADS), "keys:", list(HEADS.keys()) if HEADS else None)
# ===== Legal overrides (436‑ФЗ) =====

OBSCENE_PATTERNS = [
    r"\b(еб[ао]н|пизд|хуй|охуенн|бляд)\w*\b",
    r"\b(нахуй|пидор|сука)\b",
]

DRUG_INSTRUCTIVE = [
    r"\b(как (приготовить|сделать|варить|закладк)|дозир\w+|инструкц\w+)\b",
]

DRUG_ROMANTICIZE = [
    r"\b(кайф|оргазм от|классно|без последств|ничего страшного)\b",
]

NATURALISTIC_VIOLENCE = [
    r"\b(натуралистическ\w+|крупным планом|в деталях)\b",
    r"\b(вскрыл|внутренност|кишк|кровищ)\w*\b",
]

EXPLICIT_SEX = [
    r"\b(половой акт|вводит|фрикц\w+|эякуляц\w+|оральн\w+)\b",
]


def any_match(text: str, patterns):
    low = text.lower()
    return any(re.search(p, low) for p in patterns)


def legal_overrides(scene_text: str):
    reasons = []

    if any_match(scene_text, OBSCENE_PATTERNS):
        reasons.append("Обсценная лексика (436‑ФЗ)")
        return {"min_age": "18+", "reasons": reasons}

    if any_match(scene_text, DRUG_INSTRUCTIVE) or any_match(scene_text, DRUG_ROMANTICIZE):
        reasons.append("Наркотики: инструктивность/романтизация (436‑ФЗ)")
        return {"min_age": "18+", "reasons": reasons}

    if any_match(scene_text, NATURALISTIC_VIOLENCE):
        reasons.append("Натуралистическое насилие (436‑ФЗ)")
        return {"min_age": "18+", "reasons": reasons}

    if any_match(scene_text, EXPLICIT_SEX):
        reasons.append("Детализированное сексуальное описание (436‑ФЗ)")
        return {"min_age": "18+", "reasons": reasons}

    return None


# ===== Thresholds & severity =====

THRESH = {"None": 0.2, "Mild": 0.4, "Moderate": 0.7}


def to_severity(p: float) -> str:
    if p < THRESH["None"]:
        return "None"
    if p < THRESH["Mild"]:
        return "Mild"
    if p < THRESH["Moderate"]:
        return "Moderate"
    return "Severe"


# ===== Основная функция анализа сцены =====

CATS = ["violence", "sexual", "profanity", "alcohol_drugs", "scary"]


def analyze_scene(scene_text: str) -> dict:
    """
    Анализ одной сцены.
    Возвращает per_class:
    {
      cat: {
        "rule_score": float,
        "model_proba": float,
        "episode_max": float,
        "final_proba": float,
        "severity": str,
        "episodes": list[...]
      }, ...
    }
    """
    # rule-based + EP-фичи
    rule_scores, episodes = rule_based_score(scene_text)
    ep_feats_vec = parse_ep_features(scene_text)
    epi = episode_aggregates_for_scene(scene_text)

    # эмбеддинг сцены
    emb = scene_vector(scene_text, max_len=384, stride=320, batch_size=8, use_cache=True)
    rv = rule_vec(scene_text)

    if HEADS:
        x = np.hstack([emb, rv, ep_feats_vec, epi])
        model_probs = {cat: float(clf.predict_proba([x])[0, 1]) for cat, clf in HEADS.items()}
        epi_cat_max = {c: float(epi[i * 6 + 0]) for i, c in enumerate(CATS)}
        final_probs = {
            cat: 0.55 * model_probs[cat] + 0.25 * rule_scores[cat] + 0.20 * epi_cat_max[cat]
            for cat in CATS
        }
    else:
        model_probs = {c: 0.0 for c in CATS}
        epi_cat_max = {c: float(epi[i * 6 + 0]) for i, c in enumerate(CATS)}
        final_probs = {
            cat: 0.80 * rule_scores[cat] + 0.20 * epi_cat_max[cat]
            for cat in CATS
        }

    severity = {cat: to_severity(p) for cat, p in final_probs.items()}

    v = "violence"
    print(
        "[analyze_scene]",
        v,
        "rule_score=", rule_scores[v],
        "model_proba=", model_probs.get(v, 0.0),
        "final_proba=", final_probs[v],
    )

    per_class = {
        cat: {
            "rule_score": float(rule_scores[cat]),
            "model_proba": float(model_probs.get(cat, 0.0)),
            "episode_max": float(epi_cat_max[cat]),
            "final_proba": float(final_probs[cat]),
            "severity": severity[cat],
            "episodes": episodes[cat],
        }
        for cat in CATS
    }
    return per_class


# ===== Возраст по сцене и агрегирование =====

def age_from_scene(per_class: dict) -> str:
    """
    Правила маппинга severities -> возрастная категория для одной сцены.
    """
    if per_class["profanity"]["severity"] in ["Moderate", "Severe"]:
        return "18+"
    if per_class["sexual"]["severity"] == "Severe":
        return "18+"
    if per_class["violence"]["severity"] == "Severe":
        return "18+"

    if (
        per_class["violence"]["severity"] == "Moderate"
        or per_class["sexual"]["severity"] == "Moderate"
    ):
        return "16+"

    if per_class["alcohol_drugs"]["severity"] in ["Moderate", "Severe"]:
        return "16+"

    if per_class["scary"]["severity"] in ["Mild", "Moderate"]:
        return "12+"

    return "6+"


def aggregate_rating(scene_levels: list[str]) -> str:
    """
    Итоговый рейтинг сценария = максимум по всем сценам.
    """
    order = ["0+", "6+", "12+", "16+", "18+"]
    worst = "0+"
    for r in scene_levels:
        if order.index(r) > order.index(worst):
            worst = r
    return worst
