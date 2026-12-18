"""Müşteri kaybı tahmin servisi (FR-008, FR-015, FR-053, NFR-015, İK-002)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from ml.features import STRUCTURED_INPUT_COLUMNS
from ml.schema import _parse_iso_date, _parse_iso_timestamptz, validate_subscriber_row

DEFAULT_MODEL_PATH = Path(__file__).resolve().parent / "artifacts" / "churn_model.joblib"


def _derive_risk_signals(record: dict[str, Any]) -> list[str]:
    """Yapılandırılmış kullanım, giriş ve ödeme alanlarından okunabilir risk sinyalleri üretir."""
    signals: list[str] = []

    logins_last = int(record["logins_last_30d"])
    logins_prev = int(record["logins_prev_30d"])
    usage_mins = int(record["usage_minutes_last_30d"])
    payments_due = int(record["payments_due_last_90d"])
    late_payments = int(record["late_payments_last_90d"])

    if logins_last == 0:
        signals.append("Son 30 günde hiç giriş yapılmadı")
    elif logins_prev > 0 and logins_last <= logins_prev * 0.5:
        signals.append(f"Giriş sıklığı önceki döneme göre belirgin düştü ({logins_prev} -> {logins_last})")
    elif logins_prev > 0 and logins_last < logins_prev:
        signals.append(f"Giriş sıklığında düşüş ({logins_prev} -> {logins_last})")

    last_login_raw = record.get("last_login_at")
    last_login_present = (
        last_login_raw is not None and (not isinstance(last_login_raw, str) or bool(last_login_raw.strip()))
    )
    if not last_login_present:
        signals.append("Son giriş zamanı kaydı bulunmuyor")
    else:
        snap_dt = _parse_iso_date(record["snapshot_date"])
        login_dt = _parse_iso_timestamptz(last_login_raw)
        if snap_dt is not None and login_dt is not None:
            days_ago = (snap_dt - login_dt.date()).days
            if days_ago >= 14:
                signals.append(f"{days_ago} gündür aktif oturum yok")

    if usage_mins <= 30 and logins_last > 0:
        signals.append(f"Aylık kullanım süresi çok düşük ({usage_mins} dk)")

    if payments_due > 0 and late_payments > 0:
        signals.append(f"Son 90 günde {late_payments}/{payments_due} gecikmiş ödeme")

    if not signals:
        signals.append("Düzenli kullanım ve ödeme profili")

    return signals


class ChurnPredictor:
    """Eğitilmiş churn modelini yükleyip güvenli tekil/toplu tahmin yapar."""

    def __init__(self, model_path: str | Path | None = None) -> None:
        self.model_path = Path(model_path) if model_path is not None else DEFAULT_MODEL_PATH
        if not self.model_path.exists():
            raise FileNotFoundError(
                f"Churn model dosyası bulunamadı: {self.model_path}. "
                "Önce `python -m ml.train_churn` çalıştırın."
            )
        artifact = joblib.load(self.model_path)
        self.pipeline = artifact["pipeline"]
        self.thresholds = artifact["thresholds"]
        self.model_name = artifact["model_name"]
        self.version = artifact.get("version", "1.0.0")

    def classify_risk_level(self, probability: float) -> str:
        """Tüm aboneler için aynı doğrulama eşiklerini uygular (İK-002)."""
        if probability < float(self.thresholds["low_max"]):
            return "Düşük"
        if probability < float(self.thresholds["medium_max"]):
            return "Orta"
        return "Yüksek"

    def predict_one(self, record: dict[str, Any]) -> dict[str, Any]:
        return self.predict_batch([record])[0]

    def predict_batch(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Geçerli kayıtlar için toplu tahmin üretir; hatalı kayıtta sahte puan üretmez (FR-015)."""
        results: list[dict[str, Any] | None] = [None] * len(records)
        valid_indices: list[int] = []
        valid_rows: list[dict[str, Any]] = []

        for idx, rec in enumerate(records):
            try:
                row_errors = validate_subscriber_row(rec, row_num=idx + 1, expect_label=False)
            except Exception as exc:
                results[idx] = {
                    "status": "failed",
                    "churn_probability": None,
                    "risk_level": None,
                    "risk_signals": [],
                    "primary_risk_signal": None,
                    "error": f"Kayıt doğrulanamadı: {exc}",
                }
                continue
            if row_errors:
                results[idx] = {
                    "status": "failed",
                    "churn_probability": None,
                    "risk_level": None,
                    "risk_signals": [],
                    "primary_risk_signal": None,
                    "error": "; ".join(e.message for e in row_errors),
                }
            else:
                valid_indices.append(idx)
                valid_rows.append({col: rec.get(col, "") for col in STRUCTURED_INPUT_COLUMNS})

        if valid_rows:
            try:
                batch_df = pd.DataFrame(valid_rows, columns=list(STRUCTURED_INPUT_COLUMNS))
                probs = self.pipeline.predict_proba(batch_df)[:, 1]
                if len(probs) != len(valid_indices):
                    raise ValueError(
                        f"Model çıktı sayısı ({len(probs)}) beklenen kayıt sayısı ({len(valid_indices)}) ile eşleşmiyor."
                    )
                for pos, prob in zip(valid_indices, probs):
                    if isinstance(prob, bool):
                        raw_prob = float("nan")
                    else:
                        try:
                            raw_prob = float(prob)
                        except (TypeError, ValueError):
                            raw_prob = float("nan")
                    if not math.isfinite(raw_prob) or not (0.0 <= raw_prob <= 1.0):
                        results[pos] = {
                            "status": "failed",
                            "churn_probability": None,
                            "risk_level": None,
                            "risk_signals": [],
                            "primary_risk_signal": None,
                            "error": "Model geçersiz veya aralık dışı ayrılma olasılığı üretti.",
                        }
                        continue
                    try:
                        prob_val = round(raw_prob, 4)
                        signals = _derive_risk_signals(records[pos])
                        results[pos] = {
                            "status": "completed",
                            "churn_probability": prob_val,
                            "risk_level": self.classify_risk_level(prob_val),
                            "risk_signals": signals,
                            "primary_risk_signal": signals[0],
                            "error": None,
                        }
                    except Exception as row_exc:
                        results[pos] = {
                            "status": "failed",
                            "churn_probability": None,
                            "risk_level": None,
                            "risk_signals": [],
                            "primary_risk_signal": None,
                            "error": f"Risk tahmini tamamlanamadı: {row_exc}",
                        }
            except Exception as exc:
                for pos in valid_indices:
                    results[pos] = {
                        "status": "failed",
                        "churn_probability": None,
                        "risk_level": None,
                        "risk_signals": [],
                        "primary_risk_signal": None,
                        "error": f"Risk tahmini tamamlanamadı: {exc}",
                    }

        final_results: list[dict[str, Any]] = []
        for res in results:
            if res is None:
                final_results.append(
                    {
                        "status": "failed",
                        "churn_probability": None,
                        "risk_level": None,
                        "risk_signals": [],
                        "primary_risk_signal": None,
                        "error": "Risk tahmini sonucu üretilemedi.",
                    }
                )
            else:
                final_results.append(res)
        return final_results
