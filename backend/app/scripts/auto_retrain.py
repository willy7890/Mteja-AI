"""Retrain the Mteja-AI intent classifier.

The deployed model lives at ``backend/models/intent_classifier.pkl`` and is
loaded by ``app.services.classification_service.ClassificationService``.
This module deliberately writes a scikit-learn ``Pipeline`` artifact so the
service can call both ``predict`` and ``predict_proba``.

Two data sources are supported:

* approved rows in ``training_data`` (preferred when available),
* the bundled Kiswahili/English conversation dataset in
  ``backend/data/docs/mteja_ai_conversations.csv.csv`` (fallback).

Only ``user`` turns are trained on; assistant replies would leak answers
into the input side and produce inflated, misleading accuracy.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path
from typing import Any, Iterable

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sqlalchemy import select, create_engine
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.training_data import TrainingData

# Resolved from backend/app/scripts/ -> backend/models/
BACKEND_DIR = Path(__file__).resolve().parents[2]
MODEL_DIR = BACKEND_DIR / "models"
MODEL_PATH = MODEL_DIR / "intent_classifier.pkl"
CSV_DATA_PATH = BACKEND_DIR / "data" / "docs" / "mteja_ai_conversations.csv.csv"


def build_pipeline() -> Pipeline:
    return Pipeline(
        [
            ("tfidf", TfidfVectorizer(ngram_range=(1, 2), min_df=1, lowercase=True)),
            ("clf", LogisticRegression(class_weight="balanced", C=1.0, max_iter=1000)),
        ]
    )


def train_and_save_pipeline(texts: list[str], labels: list[str]) -> str:
    """Train a fresh classifier and persist it to the deployed model path."""
    cleaned = [
        (str(text).strip(), str(label).strip())
        for text, label in zip(texts, labels)
        if text and str(text).strip() and label and str(label).strip()
    ]
    if len(cleaned) < 5:
        raise ValueError("At least 5 labelled samples are required to train the model")

    unique_labels = {label for _, label in cleaned}
    if len(unique_labels) < 2:
        raise ValueError("At least 2 distinct intents are required to train the model")

    texts_clean, labels_clean = zip(*cleaned)
    pipeline = build_pipeline()
    pipeline.fit(list(texts_clean), list(labels_clean))

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipeline, MODEL_PATH)
    print(
        f"[AUTO-RETRAIN] Saved intent classifier to {MODEL_PATH} "
        f"({len(cleaned)} samples, {len(unique_labels)} intents)"
    )
    return str(MODEL_PATH)


def _load_csv_dataset() -> tuple[list[str], list[str]]:
    """Load user-turn conversations from the project's bundled dataset."""
    if not CSV_DATA_PATH.exists():
        return [], []

    texts: list[str] = []
    labels: list[str] = []
    with CSV_DATA_PATH.open(newline="", encoding="utf-8", errors="ignore") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return [], []
        role_key = next((k for k in reader.fieldnames if k.strip().lower() == "role"), None)
        message_key = next((k for k in reader.fieldnames if k.strip().lower() == "message"), None)
        intent_key = next((k for k in reader.fieldnames if k.strip().lower() == "intent"), None)
        if not (role_key and message_key and intent_key):
            return [], []
        for row in reader:
            if (row.get(role_key) or "").strip().lower() != "user":
                continue
            texts.append(row.get(message_key) or "")
            labels.append(row.get(intent_key) or "")
    return texts, labels


def _load_approved_training_data(dataset: Iterable[TrainingData]) -> tuple[list[str], list[str]]:
    rows = list(dataset)
    return (
        [data.prompt for data in rows],
        [data.intent or "general_inquiry" for data in rows],
    )


async def run_async_retraining_job(use_csv_fallback: bool = True) -> dict[str, Any]:
    """Async retraining pipeline for FastAPI background tasks."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(TrainingData)
            .where(TrainingData.status == "approved")
            .order_by(TrainingData.created_at.asc())
        )
        dataset = result.scalars().all()

    texts, labels = _load_approved_training_data(dataset)
    source = "training_data"
    if len(texts) < 5 and use_csv_fallback:
        csv_texts, csv_labels = _load_csv_dataset()
        if len(csv_texts) > len(texts):
            texts, labels = csv_texts, csv_labels
            source = "bundled_conversation_dataset"

    if len(texts) < 5:
        return {
            "status": "skipped",
            "reason": "insufficient_data",
            "count": len(texts),
        }

    path = train_and_save_pipeline(texts, labels)
    return {
        "status": "success",
        "artifact_path": path,
        "count": len(texts),
        "source": source,
    }


def run_sync_retraining_job(use_csv_fallback: bool = True) -> dict[str, Any]:
    """Sync retraining pipeline for standalone scripts, Airflow, or cron."""
    sync_engine = create_engine(settings.SYNC_DATABASE_URL, pool_pre_ping=True)
    try:
        with Session(sync_engine) as db:
            dataset = db.scalars(
                select(TrainingData)
                .where(TrainingData.status == "approved")
                .order_by(TrainingData.created_at.asc())
            ).all()
    except Exception as exc:
        # The bundled dataset still allows a correct local retrain when the
        # database is unavailable during setup.
        print(f"[AUTO-RETRAIN] DB unavailable, using bundled dataset: {exc}")
        dataset = []
    finally:
        sync_engine.dispose()

    texts, labels = _load_approved_training_data(dataset)
    source = "training_data"
    if len(texts) < 5 and use_csv_fallback:
        csv_texts, csv_labels = _load_csv_dataset()
        if len(csv_texts) > len(texts):
            texts, labels = csv_texts, csv_labels
            source = "bundled_conversation_dataset"

    if len(texts) < 5:
        return {
            "status": "skipped",
            "reason": "insufficient_data",
            "count": len(texts),
        }

    path = train_and_save_pipeline(texts, labels)
    return {
        "status": "success",
        "artifact_path": path,
        "count": len(texts),
        "source": source,
    }


if __name__ == "__main__":
    print(run_sync_retraining_job())
