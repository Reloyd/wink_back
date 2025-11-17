# app/api/schemas.py
from typing import List, Optional
from pydantic import BaseModel


# --- upload ---

class ScriptUploadResponse(BaseModel):
    script_id: int
    title: str
    rating: Optional[str] = None
    processed: bool
    status: str


# --- analysis ---

class Occurrence(BaseModel):
    id: int
    category_id: int
    severity: str
    description: str
    scene_number: int
    recommendation: Optional[str] = None
    justification: Optional[str] = None


class CategoryAnalysis(BaseModel):
    id: int
    type: str          # 'violence', 'sexual', ...
    label: str         # 'Насилие', ...
    severity: str      # итоговая по категории
    occurrences_count: int
    percentage: float
    occurrences: List[Occurrence]


class ScriptAnalysisResponse(BaseModel):
    script_id: int
    title: str
    rating: Optional[str] = None  # '12+' и т.п., может быть null
    status: str
    categories: List[CategoryAnalysis]


# --- report ---

class ScriptReportResponse(BaseModel):
    script_id: int
    # report_file отдавать будем как FileResponse, поэтому здесь можно оставить заглушку
    has_report: bool
