# app/db/models.py
from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, Text, ForeignKey, Float
)
from sqlalchemy.orm import relationship
from app.db.session import Base


class Script(Base):
    __tablename__ = "scripts"

    script_id = Column(Integer, primary_key=True, index=True)
    title = Column(String, nullable=True)
    file_path = Column(String, nullable=False)
    file_type = Column(String, nullable=False)
    uploaded_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    processed = Column(Boolean, default=False, nullable=False)
    last_updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    age_category = Column(String, nullable=True)  # '0+','6+','12+','16+','18+'
    status = Column(String, nullable=False, default="new")

    scenes = relationship("Scene", back_populates="script", cascade="all, delete-orphan")


class Scene(Base):
    __tablename__ = "scenes"

    scene_id = Column(Integer, primary_key=True, index=True)
    script_id = Column(Integer, ForeignKey("scripts.script_id"), nullable=False)
    scene_number = Column(Integer, nullable=False)
    title = Column(String, nullable=True)
    text = Column(Text, nullable=False)

    script = relationship("Script", back_populates="scenes")
    versions = relationship("SceneVersion", back_populates="scene", cascade="all, delete-orphan")
    violations = relationship("Violation", back_populates="scene", cascade="all, delete-orphan")


class SceneVersion(Base):
    __tablename__ = "scene_versions"

    id = Column(Integer, primary_key=True, index=True)
    scene_id = Column(Integer, ForeignKey("scenes.scene_id"), nullable=False)
    old_text = Column(Text, nullable=False)
    new_text = Column(Text, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    scene = relationship("Scene", back_populates="versions")


class Violation(Base):
    __tablename__ = "violations"

    violation_id = Column(Integer, primary_key=True, index=True)
    scene_id = Column(Integer, ForeignKey("scenes.scene_id"), nullable=False)
    category = Column(String, nullable=False)
    scene_fragment = Column(Text, nullable=False)
    severity = Column(String, nullable=False)
    probability = Column(Float, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    scene = relationship("Scene", back_populates="violations")
    feedback = relationship("Feedback", back_populates="violation", cascade="all, delete-orphan")


class Feedback(Base):
    __tablename__ = "feedback"

    id = Column(Integer, primary_key=True, index=True)
    violation_id = Column(Integer, ForeignKey("violations.violation_id"), nullable=False)
    type = Column(String, nullable=False)    # 'false_positive', 'false_negative', 'note', ...
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    violation = relationship("Violation", back_populates="feedback")
