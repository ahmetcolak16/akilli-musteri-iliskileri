"""Churn modeli öznitelik mühendisliği ve sızıntısız sklearn Pipeline yardımcıları."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

STRUCTURED_INPUT_COLUMNS: tuple[str, ...] = (
    "snapshot_date",
    "last_login_at",
    "logins_last_30d",
    "logins_prev_30d",
    "usage_minutes_last_30d",
    "subscription_started_at",
    "payments_due_last_90d",
    "late_payments_last_90d",
    "subscription_plan",
)

NUMERIC_FEATURE_COLUMNS: tuple[str, ...] = (
    "logins_last_30d",
    "logins_prev_30d",
    "usage_minutes_last_30d",
    "payments_due_last_90d",
    "late_payments_last_90d",
    "days_since_last_login",
    "has_last_login",
    "tenure_days",
    "login_diff",
    "login_ratio",
    "usage_per_login",
    "has_payment_due",
    "late_payment_rate",
)

CATEGORICAL_FEATURE_COLUMNS: tuple[str, ...] = ("subscription_plan",)


class SubscriberFeatureBuilder(BaseEstimator, TransformerMixin):
    """Yalnızca kayıt tarihi sonuna kadar bilinen yapılandırılmış alanlardan öznitelik üretir.

    `subscriber_id`, `full_name`, `latest_support_message` ve `churned_next_30d`
    sütunları kesinlikle kullanılmaz.
    """

    def fit(self, X: pd.DataFrame, y: Any = None) -> "SubscriberFeatureBuilder":
        return self

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:
        df = X.loc[:, list(STRUCTURED_INPUT_COLUMNS)].copy()

        snapshot_dt = pd.to_datetime(
            df["snapshot_date"], format="ISO8601", errors="raise", utc=True
        ).dt.normalize()
        started_dt = pd.to_datetime(
            df["subscription_started_at"], format="ISO8601", errors="raise", utc=True
        ).dt.normalize()

        last_login_raw = df["last_login_at"].map(
            lambda v: np.nan if v is None or (isinstance(v, str) and not v.strip()) else v
        )
        last_login_dt = pd.to_datetime(
            last_login_raw, format="ISO8601", errors="coerce", utc=True
        ).dt.normalize()

        has_last_login = last_login_dt.notna().astype(float)
        days_since_last_login = (snapshot_dt - last_login_dt).dt.days.astype(float)
        days_since_last_login = days_since_last_login.where(days_since_last_login >= 0, 0.0)

        tenure_days = (snapshot_dt - started_dt).dt.days.astype(float).clip(lower=0.0)

        logins_last = pd.to_numeric(df["logins_last_30d"], errors="raise").astype(float)
        logins_prev = pd.to_numeric(df["logins_prev_30d"], errors="raise").astype(float)
        usage_mins = pd.to_numeric(df["usage_minutes_last_30d"], errors="raise").astype(float)
        payments_due = pd.to_numeric(df["payments_due_last_90d"], errors="raise").astype(float)
        late_payments = pd.to_numeric(df["late_payments_last_90d"], errors="raise").astype(float)

        login_diff = logins_last - logins_prev
        login_ratio = (logins_last + 1.0) / (logins_prev + 1.0)
        usage_per_login = usage_mins / np.maximum(logins_last, 1.0)
        has_payment_due = (payments_due > 0).astype(float)
        late_payment_rate = np.where(payments_due > 0, late_payments / np.maximum(payments_due, 1.0), 0.0)

        out = pd.DataFrame(
            {
                "logins_last_30d": logins_last,
                "logins_prev_30d": logins_prev,
                "usage_minutes_last_30d": usage_mins,
                "payments_due_last_90d": payments_due,
                "late_payments_last_90d": late_payments,
                "days_since_last_login": days_since_last_login,
                "has_last_login": has_last_login,
                "tenure_days": tenure_days,
                "login_diff": login_diff,
                "login_ratio": login_ratio,
                "usage_per_login": usage_per_login,
                "has_payment_due": has_payment_due,
                "late_payment_rate": late_payment_rate,
                "subscription_plan": df["subscription_plan"].astype(str).str.strip(),
            },
            index=df.index,
        )
        return out


def make_churn_pipeline(estimator: BaseEstimator, scale_numeric: bool = False) -> Pipeline:
    """Eğitim verisinden öğrenen ön işleme + sınıflandırıcı Pipeline'ı oluşturur."""
    numeric_steps: list[tuple[str, Any]] = [("imputer", SimpleImputer(strategy="median"))]
    if scale_numeric:
        numeric_steps.append(("scaler", StandardScaler()))

    preprocessor = ColumnTransformer(
        transformers=[
            ("num", Pipeline(numeric_steps), list(NUMERIC_FEATURE_COLUMNS)),
            (
                "cat",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False),
                list(CATEGORICAL_FEATURE_COLUMNS),
            ),
        ],
        remainder="drop",
    )

    return Pipeline(
        steps=[
            ("features", SubscriberFeatureBuilder()),
            ("preprocessor", preprocessor),
            ("classifier", estimator),
        ]
    )
