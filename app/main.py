# app/main.py
from fastapi import FastAPI
from app.api.routes_script import router as script_router
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Age Rating Backend")

# эндпоинты подключим позже
app.include_router(script_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],          # любой origin
    allow_methods=["*"],          # любые методы
    allow_headers=["*"],          # любые заголовки
    # allow_credentials оставляем False по умолчанию
)