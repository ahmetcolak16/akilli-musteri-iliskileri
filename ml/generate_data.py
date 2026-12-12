"""Sentetik abone verisi üreticisi (kronolojik abonelik dönemleri, yeniden abonelik ve tutarlılık kuralları).

Kullanım:
    python -m ml.generate_data --seed 42
"""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np

from ml.schema import LABEL_COLUMN, REQUIRED_COLUMNS, validate_csv_file

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OBSERVATION_END_DATE = date(2026, 12, 7)

FIRST_NAMES: tuple[str, ...] = (
    "Deniz", "Ece", "Kerem", "Derya", "Mert", "Arda", "Selin", "Barış", "Canan", "Zeynep",
    "Emre", "Elif", "Burak", "İrem", "Kaan", "Ayşe", "Onur", "Melis", "Tolga", "Ceren",
    "Yusuf", "Buse", "Oğuz", "Aslı", "Eren", "Gamze", "Murat", "Seda", "Serkan", "Defne",
)

LAST_NAMES: tuple[str, ...] = (
    "Örnek", "Yıldız", "Aksoy", "Kılıç", "Karaca", "Koç", "Doğan", "Erdem", "Çelik", "Tekin",
    "Yılmaz", "Kaya", "Demir", "Şahin", "Öztürk", "Aydın", "Arslan", "Polat", "Kurt", "Bulut",
)

SUPPORT_TEMPLATES: dict[str, list[str]] = {
    "Ödeme": [
        "Bu ay faturamda iki kez çekim yapılmış, fazla tutarın iadesini rica ediyorum.",
        "Kart bilgilerimi güncelledim ancak ödeme hâlâ beklemede görünüyor.",
        "Fatura tutarı geçen aya göre farklı görünüyor, detayını öğrenebilir miyim?",
        "Otomatik ödeme talimatım başarısız olmuş, tekrar çekim nasıl yapılır?",
    ],
    "Teknik Sorun": [
        "Uygulama açılışta sürekli çöküyor, son güncellemeden sonra giriş yapamıyorum.",
        "Televizyondaki oynatma hatasından sonra oturum açılmadı, video donuyor.",
        "Mobil ve masaüstü arasında verilerim senkronize olmuyor, hata kodu alıyorum.",
        "Yeni cihaz doğrulamasından sonra izleme listem yüklenmiyor.",
    ],
    "İptal Talebi": [
        "Aboneliğimi nasıl iptal edebilirim? Ay sonunda kartımdan çekim yapılmasını istemiyorum.",
        "Üyeliğimi sonlandırmak istiyorum, otomatik yenilemeyi kapatır mısınız?",
        "Artık kullanmıyorum, ücretli paketimi iptal edip ücretsiz plana geçmek istiyorum.",
        "Bu ay sonunda aboneliğimin iptal edilmesini talep ediyorum.",
    ],
    "Diğer": [
        "Paket karşılaştırma ekranında yıllık plan indirim oranını göremedim, bilgi alabilir miyim?",
        "Profil e-posta adresimi değiştirmek istiyorum, ayarlarda bulamadım.",
        "Ekip arkadaşım için ek kullanıcı daveti nasıl gönderiliyor?",
        "Yeni eklenen raporlama ekranı oldukça kullanışlı olmuş, teşekkürler.",
    ],
}


@dataclass
class SubscriptionPeriod:
    """Veri üretiminde kullanılan iç abonelik dönemi temsili (CSV veya modele aktarılmaz)."""

    subscription_period_id: str
    subscriber_id: str
    full_name: str
    subscription_started_at: date
    subscription_end_date: date | None = None
    end_reason: str | None = None  # None | "churn_expired" | "downgrade_to_free"
    resubscription_date: date | None = None
    plan_history: list[tuple[date, str]] = field(default_factory=list)
    cancel_requested_at: date | None = None


@dataclass(frozen=True)
class LoginEvent:
    """Abone bazlı ortak giriş geçmişindeki tekil oturum olayı (CSV veya modele aktarılmaz)."""

    timestamp_utc: datetime
    duration_minutes: int


def _sigmoid(x: np.ndarray | float) -> np.ndarray | float:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -20.0, 20.0)))


def active_plan_on(period: SubscriptionPeriod, target_date: date) -> str:
    """Belirtilen tarihte geçerli olan ücretli paketi döndürür."""
    current = period.plan_history[0][1]
    for change_dt, plan in period.plan_history:
        if change_dt <= target_date:
            current = plan
    return current


def compute_churn_label(
    period: SubscriptionPeriod,
    snapshot_date: date,
    observation_end_date: date = OBSERVATION_END_DATE,
) -> int | None:
    """Kayıt tarihinden sonraki 30 günlük takip penceresine göre churn etiketini hesaplar.

    - Aktif ücretli abonelik yoksa veya 30 günlük takip süresi tamamlanmadan
      henüz ayrılma gözlenmemişse `None` döndürür (eğitim kümesine alınmaz).
    """
    if snapshot_date < period.subscription_started_at:
        return None
    if period.subscription_end_date is not None and snapshot_date >= period.subscription_end_date:
        return None

    followup_end = snapshot_date + timedelta(days=30)
    if (
        period.subscription_end_date is not None
        and snapshot_date < period.subscription_end_date <= followup_end
    ):
        if period.subscription_end_date <= observation_end_date:
            return 1
        return None

    if followup_end > observation_end_date:
        return None
    return 0


def _active_dates_in_range(
    periods: list[SubscriptionPeriod],
    start_dt: date,
    end_dt: date,
) -> list[date]:
    """Verilen [start_dt, end_dt] aralığında abonenin aktif ücretli olduğu günleri döndürür."""
    active_days: list[date] = []
    cur = start_dt
    while cur <= end_dt:
        for p in periods:
            if p.subscription_started_at <= cur and (
                p.subscription_end_date is None or cur < p.subscription_end_date
            ):
                active_days.append(cur)
                break
        cur += timedelta(days=1)
    return active_days


def _generate_login_events_for_interval(
    rng: np.random.Generator,
    active_dates: list[date],
    count: int,
    min_duration: int = 8,
    max_duration: int = 28,
) -> list[LoginEvent]:
    """Verilen aktif ücretli günler üzerinde kronolojik sentetik giriş olayları üretir."""
    if not active_dates or count <= 0:
        return []
    events: list[LoginEvent] = []
    for _ in range(count):
        chosen_dt = active_dates[int(rng.integers(0, len(active_dates)))]
        ts = datetime(
            chosen_dt.year,
            chosen_dt.month,
            chosen_dt.day,
            int(rng.integers(6, 23)),
            int(rng.integers(0, 60)),
            int(rng.integers(0, 60)),
            tzinfo=timezone.utc,
        )
        duration = int(rng.integers(min_duration, max_duration + 1))
        events.append(LoginEvent(timestamp_utc=ts, duration_minutes=duration))
    return events


def derive_login_metrics(
    events: list[LoginEvent],
    snapshot_date: date,
    track_last_login: bool,
) -> dict[str, Any]:
    """Ortak giriş olayları geçmişinden kayıt tarihine ait giriş ve kullanım alanlarını türetir."""
    events_upto = [e for e in events if e.timestamp_utc.date() <= snapshot_date]
    last_30_start = snapshot_date - timedelta(days=29)
    prev_30_start = snapshot_date - timedelta(days=59)
    prev_30_end = snapshot_date - timedelta(days=30)

    events_last_30 = [
        e for e in events_upto if last_30_start <= e.timestamp_utc.date() <= snapshot_date
    ]
    events_prev_30 = [
        e for e in events_upto if prev_30_start <= e.timestamp_utc.date() <= prev_30_end
    ]

    logins_last = len(events_last_30)
    logins_prev = len(events_prev_30)
    usage_mins = sum(e.duration_minutes for e in events_last_30)

    last_login_dt = max((e.timestamp_utc for e in events_upto), default=None)
    if track_last_login and last_login_dt is not None:
        last_login_str = last_login_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        last_login_str = ""

    effective_days = (
        float((snapshot_date - last_login_dt.date()).days) if last_login_dt is not None else 75.0
    )
    return {
        "last_login_at": last_login_str,
        "logins_last_30d": logins_last,
        "logins_prev_30d": logins_prev,
        "usage_minutes_last_30d": usage_mins,
        "_effective_days_since_login": effective_days,
    }


def _append_initial_login_events(
    rng: np.random.Generator,
    events: list[LoginEvent],
    segment: str,
    periods: list[SubscriptionPeriod],
    snapshot_date: date,
) -> None:
    """İlk kayıt tarihine kadar olan ayrık pencereler için ortak giriş olaylarını ekler."""
    older_dates = _active_dates_in_range(
        periods, snapshot_date - timedelta(days=110), snapshot_date - timedelta(days=60)
    )
    prev_30_dates = _active_dates_in_range(
        periods, snapshot_date - timedelta(days=59), snapshot_date - timedelta(days=30)
    )
    last_30_dates = _active_dates_in_range(
        periods, snapshot_date - timedelta(days=29), snapshot_date
    )

    if older_dates:
        older_count = int(rng.integers(1, 5))
        events.extend(_generate_login_events_for_interval(rng, older_dates, older_count, 8, 25))

    if segment == "healthy":
        prev_count = int(rng.integers(8, 24)) if prev_30_dates else 0
        last_count = int(rng.integers(6, 26))
        dur_range = (14, 32)
        recent_dates = [d for d in last_30_dates if (snapshot_date - d).days <= 6] or last_30_dates
        events.extend(_generate_login_events_for_interval(rng, prev_30_dates, prev_count, 12, 28))
        events.extend(
            _generate_login_events_for_interval(rng, recent_dates, last_count, dur_range[0], dur_range[1])
        )
    elif segment == "declining":
        prev_count = int(rng.integers(10, 24)) if prev_30_dates else 0
        last_count = int(rng.integers(1, 6))
        dur_range = (8, 20)
        older_last_dates = [d for d in last_30_dates if (snapshot_date - d).days >= 5] or last_30_dates
        events.extend(_generate_login_events_for_interval(rng, prev_30_dates, prev_count, 10, 24))
        events.extend(
            _generate_login_events_for_interval(rng, older_last_dates, last_count, dur_range[0], dur_range[1])
        )
    elif segment == "dormant_prev":
        prev_count = int(rng.integers(2, 14)) if prev_30_dates else 0
        events.extend(_generate_login_events_for_interval(rng, prev_30_dates, prev_count, 8, 20))
    elif segment == "dormant_old":
        pass
    else:  # payment_risk
        prev_count = int(rng.integers(4, 16)) if prev_30_dates else 0
        last_count = int(rng.integers(1, 12))
        events.extend(_generate_login_events_for_interval(rng, prev_30_dates, prev_count, 10, 24))
        events.extend(_generate_login_events_for_interval(rng, last_30_dates, last_count, 10, 24))


def _append_followup_login_events(
    rng: np.random.Generator,
    events: list[LoginEvent],
    segment: str,
    periods: list[SubscriptionPeriod],
    prev_snapshot_date: date,
    snapshot_date: date,
) -> None:
    """Önceki kayıt tarihinden sonraki (prev_snapshot_date, snapshot_date] aralığına yeni girişler ekler."""
    after_start = prev_snapshot_date + timedelta(days=1)
    if after_start > snapshot_date:
        return

    last_30_start = max(after_start, snapshot_date - timedelta(days=29))
    mid_end = last_30_start - timedelta(days=1)

    if mid_end >= after_start and segment not in ("dormant_prev", "dormant_old"):
        mid_dates = _active_dates_in_range(periods, after_start, mid_end)
        if mid_dates:
            mid_count = int(rng.integers(1, max(2, min(8, len(mid_dates))) + 1))
            events.extend(_generate_login_events_for_interval(rng, mid_dates, mid_count, 10, 25))

    last_dates = _active_dates_in_range(periods, last_30_start, snapshot_date)
    if not last_dates:
        return

    if segment == "healthy":
        recent_dates = [d for d in last_dates if (snapshot_date - d).days <= 6] or last_dates
        events.extend(
            _generate_login_events_for_interval(rng, recent_dates, int(rng.integers(6, 22)), 14, 32)
        )
    elif segment == "declining":
        older_last = [d for d in last_dates if (snapshot_date - d).days >= 5] or last_dates
        events.extend(
            _generate_login_events_for_interval(rng, older_last, int(rng.integers(1, 5)), 8, 20)
        )
    elif segment in ("dormant_prev", "dormant_old"):
        pass
    else:  # payment_risk
        events.extend(
            _generate_login_events_for_interval(rng, last_dates, int(rng.integers(1, 10)), 10, 24)
        )


def _generate_payment_and_support(
    rng: np.random.Generator,
    segment: str,
    periods: list[SubscriptionPeriod],
    snapshot_date: date,
    login_metrics: dict[str, Any],
) -> dict[str, Any]:
    """Ödeme alanlarını ve destek mesajını abonelik dönemleriyle tutarlı üretir."""
    active_90d_count = len(
        _active_dates_in_range(periods, snapshot_date - timedelta(days=89), snapshot_date)
    )

    if active_90d_count < 20:
        payments_due = 0
        late_payments = 0
    elif active_90d_count < 45:
        payments_due = 1
        late_payments = 1 if (segment == "payment_risk" or (segment != "healthy" and rng.random() < 0.25)) else 0
    elif active_90d_count < 75:
        payments_due = 2
        if segment == "payment_risk":
            late_payments = int(rng.integers(1, 3))
        elif segment in ("declining", "dormant_prev", "dormant_old"):
            late_payments = 1 if rng.random() < 0.30 else 0
        else:
            late_payments = 1 if rng.random() < 0.06 else 0
    else:
        payments_due = int(rng.choice([3, 3, 4], p=[0.7, 0.2, 0.1]))
        if segment == "payment_risk":
            late_payments = int(rng.integers(1, payments_due + 1))
        elif segment in ("declining", "dormant_prev", "dormant_old"):
            late_payments = int(rng.choice([0, 0, 1], p=[0.6, 0.25, 0.15]))
        else:
            late_payments = 1 if rng.random() < 0.06 else 0
        late_payments = min(late_payments, payments_due)

    if rng.random() < 0.22:
        if segment == "payment_risk":
            cat = str(rng.choice(["Ödeme", "İptal Talebi"], p=[0.7, 0.3]))
        elif segment in ("dormant_prev", "dormant_old"):
            cat = str(rng.choice(["İptal Talebi", "Teknik Sorun", "Diğer"], p=[0.55, 0.30, 0.15]))
        elif segment == "declining":
            cat = str(rng.choice(["Teknik Sorun", "İptal Talebi", "Ödeme", "Diğer"], p=[0.40, 0.30, 0.15, 0.15]))
        else:
            cat = str(rng.choice(list(SUPPORT_TEMPLATES.keys()), p=[0.20, 0.20, 0.05, 0.55]))
        support_msg = str(rng.choice(SUPPORT_TEMPLATES[cat]))
    else:
        support_msg = ""

    return {
        **login_metrics,
        "payments_due_last_90d": payments_due,
        "late_payments_last_90d": late_payments,
        "latest_support_message": support_msg,
    }


def _compute_churn_probability(
    behavior: dict[str, Any],
    tenure_days: int,
    plan: str,
    unobserved_risk: float,
) -> float:
    payments_due = behavior["payments_due_last_90d"]
    late_payments = behavior["late_payments_last_90d"]
    logins_last = behavior["logins_last_30d"]
    logins_prev = behavior["logins_prev_30d"]
    usage_mins = behavior["usage_minutes_last_30d"]
    days_since_login = behavior["_effective_days_since_login"]

    late_rate = (late_payments / payments_due) if payments_due > 0 else 0.0
    login_drop = max(logins_prev - logins_last, 0) / max(logins_prev, 1)
    plan_offset = {"Basic": 0.25, "Standard": 0.0, "Premium": -0.35}[plan]

    logit = (
        -1.30
        - 0.14 * min(logins_last, 20)
        + 1.35 * login_drop
        - 0.004 * min(usage_mins, 400)
        + 0.050 * min(days_since_login, 65.0)
        + 1.75 * late_rate
        - 0.0018 * min(tenure_days, 600)
        + plan_offset
        + unobserved_risk
    )
    return float(_sigmoid(logit))


def _row_from_snapshot(
    period: SubscriptionPeriod,
    snapshot_date: date,
    behavior: dict[str, Any],
    churn_label: int | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "subscriber_id": period.subscriber_id,
        "full_name": period.full_name,
        "snapshot_date": snapshot_date.isoformat(),
        "last_login_at": behavior["last_login_at"],
        "logins_last_30d": behavior["logins_last_30d"],
        "logins_prev_30d": behavior["logins_prev_30d"],
        "usage_minutes_last_30d": behavior["usage_minutes_last_30d"],
        "subscription_started_at": period.subscription_started_at.isoformat(),
        "payments_due_last_90d": behavior["payments_due_last_90d"],
        "late_payments_last_90d": behavior["late_payments_last_90d"],
        "latest_support_message": behavior["latest_support_message"],
        "subscription_plan": active_plan_on(period, snapshot_date),
    }
    if churn_label is not None:
        row[LABEL_COLUMN] = churn_label
    return row


def generate_training_lifecycle_bundle(seed: int = 42) -> dict[str, Any]:
    """3.000 kayıtlı ve 2.000 benzersiz aboneli kronolojik eğitim veri kümesini üretir."""
    rng = np.random.default_rng(seed)
    all_periods: list[SubscriptionPeriod] = []
    subscriber_periods_map: dict[str, list[SubscriptionPeriod]] = {}
    subscriber_events_map: dict[str, list[LoginEvent]] = {}
    training_rows: list[dict[str, Any]] = []
    resubscribed_ids: set[str] = set()
    resubscribed_within_30d_ids: set[str] = set()
    plan_switched_ids: set[str] = set()
    cancel_after_30d_ids: set[str] = set()

    n_subscribers = 2000
    n_two_snapshot_subs = 1000

    for idx in range(1, n_subscribers + 1):
        sub_id = f"TRN-{idx:04d}"
        full_name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        plan_1 = str(rng.choice(["Basic", "Standard", "Premium"], p=[0.40, 0.38, 0.22]))
        unobserved_risk = float(rng.normal(0.0, 0.80))
        track_last_login = bool(rng.random() >= 0.05)
        is_two_snap = idx <= n_two_snapshot_subs

        if is_two_snap:
            snap_1 = date(2026, 6, 20) + timedelta(days=int(rng.integers(0, 45)))
        else:
            snap_1 = date(2026, 8, 15) + timedelta(days=int(rng.integers(0, 75)))

        tenure_1 = int(rng.integers(35, 650))
        start_1 = snap_1 - timedelta(days=tenure_1)

        p1 = SubscriptionPeriod(
            subscription_period_id=f"{sub_id}-P1",
            subscriber_id=sub_id,
            full_name=full_name,
            subscription_started_at=start_1,
            plan_history=[(start_1, plan_1)],
        )
        sub_periods = [p1]
        sub_events: list[LoginEvent] = []

        segment_1 = str(
            rng.choice(
                ["healthy", "declining", "dormant_prev", "dormant_old", "payment_risk"],
                p=[0.45, 0.23, 0.11, 0.07, 0.14],
            )
        )
        _append_initial_login_events(rng, sub_events, segment_1, sub_periods, snap_1)
        login_m_1 = derive_login_metrics(sub_events, snap_1, track_last_login=track_last_login)
        beh_1 = _generate_payment_and_support(rng, segment_1, sub_periods, snap_1, login_m_1)

        prob_1 = _compute_churn_probability(
            beh_1, tenure_days=(snap_1 - start_1).days, plan=plan_1, unobserved_risk=unobserved_risk
        )
        will_churn_1 = bool(rng.binomial(1, prob_1))

        if will_churn_1:
            end_offset = int(rng.integers(2, 31))
            p1.subscription_end_date = snap_1 + timedelta(days=end_offset)
            p1.end_reason = str(rng.choice(["churn_expired", "downgrade_to_free"], p=[0.80, 0.20]))
            p1.cancel_requested_at = snap_1 + timedelta(days=int(rng.integers(0, end_offset)))

            label_1 = compute_churn_label(p1, snap_1, OBSERVATION_END_DATE)
            assert label_1 == 1
            training_rows.append(_row_from_snapshot(p1, snap_1, beh_1, churn_label=label_1))

            if is_two_snap:
                if rng.random() < 0.35:
                    gap = int(rng.integers(5, max(6, 29 - end_offset + 1))) if end_offset < 25 else int(rng.integers(5, 16))
                else:
                    gap = int(rng.integers(18, 42))
                start_2 = p1.subscription_end_date + timedelta(days=gap)
                p1.resubscription_date = start_2
                resubscribed_ids.add(sub_id)
                if start_2 <= snap_1 + timedelta(days=30):
                    resubscribed_within_30d_ids.add(sub_id)

                plan_2 = str(rng.choice(["Basic", "Standard", "Premium"], p=[0.35, 0.40, 0.25]))
                p2 = SubscriptionPeriod(
                    subscription_period_id=f"{sub_id}-P2",
                    subscriber_id=sub_id,
                    full_name=full_name,
                    subscription_started_at=start_2,
                    plan_history=[(start_2, plan_2)],
                )
                sub_periods.append(p2)

                snap_2 = start_2 + timedelta(days=int(rng.integers(7, 26)))
                if snap_2 > date(2026, 11, 5):
                    snap_2 = date(2026, 11, 5)
                if snap_2 <= start_2:
                    snap_2 = start_2 + timedelta(days=1)

                segment_2 = str(
                    rng.choice(
                        ["healthy", "declining", "dormant_prev", "payment_risk"],
                        p=[0.55, 0.22, 0.10, 0.13],
                    )
                )
                _append_followup_login_events(
                    rng, sub_events, segment_2, sub_periods, snap_1, snap_2
                )
                login_m_2 = derive_login_metrics(sub_events, snap_2, track_last_login=track_last_login)
                beh_2 = _generate_payment_and_support(rng, segment_2, sub_periods, snap_2, login_m_2)

                prob_2 = _compute_churn_probability(
                    beh_2,
                    tenure_days=(snap_2 - start_2).days,
                    plan=plan_2,
                    unobserved_risk=float(rng.normal(0.0, 0.75)),
                )
                if rng.binomial(1, prob_2):
                    end_2_offset = int(rng.integers(2, 31))
                    p2.subscription_end_date = snap_2 + timedelta(days=end_2_offset)
                    p2.end_reason = "churn_expired"

                label_2 = compute_churn_label(p2, snap_2, OBSERVATION_END_DATE)
                assert label_2 in (0, 1)
                training_rows.append(_row_from_snapshot(p2, snap_2, beh_2, churn_label=label_2))
        else:
            if rng.random() < 0.04:
                p1.cancel_requested_at = snap_1 - timedelta(days=int(rng.integers(1, 5)))
                cancel_after_30d_ids.add(sub_id)
                if not is_two_snap:
                    p1.subscription_end_date = snap_1 + timedelta(days=int(rng.integers(32, 45)))
                    p1.end_reason = "churn_expired"

            label_1 = compute_churn_label(p1, snap_1, OBSERVATION_END_DATE)
            assert label_1 == 0
            training_rows.append(_row_from_snapshot(p1, snap_1, beh_1, churn_label=label_1))

            if is_two_snap:
                snap_2 = snap_1 + timedelta(days=int(rng.integers(30, 48)))
                if snap_2 > date(2026, 11, 5):
                    snap_2 = date(2026, 11, 5)

                if rng.random() < 0.15:
                    other_plans = [pl for pl in ("Basic", "Standard", "Premium") if pl != plan_1]
                    new_plan = str(rng.choice(other_plans))
                    switch_dt = snap_1 + timedelta(days=int(rng.integers(5, 25)))
                    p1.plan_history.append((switch_dt, new_plan))
                    plan_switched_ids.add(sub_id)

                segment_2 = str(
                    rng.choice(
                        ["healthy", "declining", "dormant_prev", "dormant_old", "payment_risk"],
                        p=[0.44, 0.24, 0.11, 0.07, 0.14],
                    )
                )
                _append_followup_login_events(
                    rng, sub_events, segment_2, sub_periods, snap_1, snap_2
                )
                login_m_2 = derive_login_metrics(sub_events, snap_2, track_last_login=track_last_login)
                beh_2 = _generate_payment_and_support(rng, segment_2, sub_periods, snap_2, login_m_2)

                active_plan_2 = active_plan_on(p1, snap_2)
                prob_2 = _compute_churn_probability(
                    beh_2,
                    tenure_days=(snap_2 - start_1).days,
                    plan=active_plan_2,
                    unobserved_risk=unobserved_risk,
                )
                if rng.binomial(1, prob_2):
                    end_2_offset = int(rng.integers(2, 31))
                    p1.subscription_end_date = snap_2 + timedelta(days=end_2_offset)
                    p1.end_reason = str(rng.choice(["churn_expired", "downgrade_to_free"], p=[0.80, 0.20]))

                label_2 = compute_churn_label(p1, snap_2, OBSERVATION_END_DATE)
                assert label_2 in (0, 1)
                training_rows.append(_row_from_snapshot(p1, snap_2, beh_2, churn_label=label_2))

        sub_events.sort(key=lambda e: e.timestamp_utc)
        all_periods.extend(sub_periods)
        subscriber_periods_map[sub_id] = sub_periods
        subscriber_events_map[sub_id] = sub_events

    return {
        "rows": training_rows,
        "periods": all_periods,
        "subscriber_periods": subscriber_periods_map,
        "subscriber_login_events": subscriber_events_map,
        "resubscribed_ids": sorted(resubscribed_ids),
        "resubscribed_within_30d_ids": sorted(resubscribed_within_30d_ids),
        "plan_switched_ids": sorted(plan_switched_ids),
        "cancel_after_30d_ids": sorted(cancel_after_30d_ids),
    }


def _generate_upload_1000_rows(rng: np.random.Generator) -> list[dict[str, Any]]:
    """1.000 satırlık, ortak giriş geçmişi mantığıyla uyumlu yükleme CSV verisi üretir."""
    rows: list[dict[str, Any]] = []
    base_snapshot = OBSERVATION_END_DATE

    for idx in range(1, 1001):
        sub_id = f"SUB-{idx:04d}"
        full_name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        plan = str(rng.choice(["Basic", "Standard", "Premium"], p=[0.40, 0.38, 0.22]))
        snap_dt = base_snapshot - timedelta(days=int(rng.integers(0, 5)))
        track_last_login = bool(rng.random() >= 0.05)

        if rng.random() < 0.06:
            started_dt = snap_dt - timedelta(days=int(rng.integers(5, 19)))
        else:
            started_dt = snap_dt - timedelta(days=int(rng.integers(35, 680)))

        period = SubscriptionPeriod(
            subscription_period_id=f"{sub_id}-P1",
            subscriber_id=sub_id,
            full_name=full_name,
            subscription_started_at=started_dt,
            plan_history=[(started_dt, plan)],
        )
        segment = str(
            rng.choice(
                ["healthy", "declining", "dormant_prev", "dormant_old", "payment_risk"],
                p=[0.46, 0.23, 0.11, 0.06, 0.14],
            )
        )
        events: list[LoginEvent] = []
        _append_initial_login_events(rng, events, segment, [period], snap_dt)
        login_m = derive_login_metrics(events, snap_dt, track_last_login=track_last_login)
        beh = _generate_payment_and_support(rng, segment, [period], snap_dt, login_m)
        rows.append(_row_from_snapshot(period, snap_dt, beh, churn_label=None))

    return rows


def _build_demo_small_rows() -> list[dict[str, Any]]:
    """18 satırlık küçük demo CSV verisi (tüm giriş, kullanım, ödeme ve boşluk kurallarıyla tutarlı)."""
    return [
        # Son 30 günde giriş var (>0) -> last_login_at son 30 gün içinde
        {"subscriber_id": "DEMO-001", "full_name": "Deniz Örnek", "snapshot_date": "2026-12-07", "last_login_at": "2026-11-23T14:10:00Z", "logins_last_30d": 1, "logins_prev_30d": 14, "usage_minutes_last_30d": 18, "subscription_started_at": "2026-03-10", "payments_due_last_90d": 3, "late_payments_last_90d": 1, "latest_support_message": "Aboneliğimi nasıl iptal edebilirim? Ay sonunda kartımdan çekim yapılmasını istemiyorum, lütfen onaylayın.", "subscription_plan": "Premium"},
        {"subscriber_id": "DEMO-002", "full_name": "Ece Yıldız", "snapshot_date": "2026-12-07", "last_login_at": "2026-11-26T09:30:00Z", "logins_last_30d": 2, "logins_prev_30d": 16, "usage_minutes_last_30d": 25, "subscription_started_at": "2025-11-15", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "Televizyondaki oynatma hatasından sonra oturum açılmadı, sorun çözülmezse üyeliği kapatacağım.", "subscription_plan": "Premium"},
        {"subscriber_id": "DEMO-003", "full_name": "Kerem Aksoy", "snapshot_date": "2026-12-07", "last_login_at": "2026-11-19T18:45:00Z", "logins_last_30d": 2, "logins_prev_30d": 11, "usage_minutes_last_30d": 30, "subscription_started_at": "2026-06-01", "payments_due_last_90d": 3, "late_payments_last_90d": 2, "latest_support_message": "Faturamda iki kez çekim yapılmış, iade edilmezse aboneliğimi iptal edeceğim.", "subscription_plan": "Standard"},
        # logins_last_30d=0, logins_prev_30d=9, usage=0, last_login_at BOŞ (bilinmiyor)
        {"subscriber_id": "DEMO-004", "full_name": "Derya Kılıç", "snapshot_date": "2026-12-07", "last_login_at": "", "logins_last_30d": 0, "logins_prev_30d": 9, "usage_minutes_last_30d": 0, "subscription_started_at": "2026-05-20", "payments_due_last_90d": 3, "late_payments_last_90d": 2, "latest_support_message": "", "subscription_plan": "Basic"},
        {"subscriber_id": "DEMO-005", "full_name": "Mert Karaca", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-02T11:20:00Z", "logins_last_30d": 5, "logins_prev_30d": 13, "usage_minutes_last_30d": 85, "subscription_started_at": "2026-02-14", "payments_due_last_90d": 3, "late_payments_last_90d": 1, "latest_support_message": "", "subscription_plan": "Standard"},
        # Yeni abone (< 30 gün) -> payments_due_last_90d=0, logins_prev_30d=0
        {"subscriber_id": "DEMO-006", "full_name": "Arda Koç", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-01T20:00:00Z", "logins_last_30d": 6, "logins_prev_30d": 0, "usage_minutes_last_30d": 110, "subscription_started_at": "2026-11-22", "payments_due_last_90d": 0, "late_payments_last_90d": 0, "latest_support_message": "Yeni cihaz doğrulamasından sonra izleme listem yavaş açılıyor.", "subscription_plan": "Basic"},
        {"subscriber_id": "DEMO-007", "full_name": "Selin Doğan", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-04T16:15:00Z", "logins_last_30d": 7, "logins_prev_30d": 10, "usage_minutes_last_30d": 140, "subscription_started_at": "2025-09-01", "payments_due_last_90d": 3, "late_payments_last_90d": 1, "latest_support_message": "Kurumsal fatura PDF dosyasını nereden indirebilirim?", "subscription_plan": "Premium"},
        {"subscriber_id": "DEMO-008", "full_name": "Barış Erdem", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-07T10:05:00Z", "logins_last_30d": 22, "logins_prev_30d": 19, "usage_minutes_last_30d": 540, "subscription_started_at": "2024-10-12", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "Son güncellemedeki arayüz hızı çok iyi olmuş, teşekkürler.", "subscription_plan": "Premium"},
        {"subscriber_id": "DEMO-009", "full_name": "Canan Çelik", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-06T21:40:00Z", "logins_last_30d": 18, "logins_prev_30d": 16, "usage_minutes_last_30d": 410, "subscription_started_at": "2025-04-18", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "", "subscription_plan": "Standard"},
        {"subscriber_id": "DEMO-010", "full_name": "Zeynep Tekin", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-06T12:00:00Z", "logins_last_30d": 15, "logins_prev_30d": 14, "usage_minutes_last_30d": 320, "subscription_started_at": "2025-08-22", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "Standard pakete geçersem mevcut verilerim korunur mu?", "subscription_plan": "Basic"},
        # logins_last_30d=0, logins_prev_30d=7, usage=0 -> last_login_at önceki 30 gün penceresinde (42 gün önce)
        {"subscriber_id": "DEMO-011", "full_name": "Emre Yılmaz", "snapshot_date": "2026-12-07", "last_login_at": "2026-10-26T10:15:00Z", "logins_last_30d": 0, "logins_prev_30d": 7, "usage_minutes_last_30d": 0, "subscription_started_at": "2026-04-03", "payments_due_last_90d": 3, "late_payments_last_90d": 1, "latest_support_message": "Uygulamaya giriş yapamıyorum, şifre sıfırlama bağlantısı gelmiyor.", "subscription_plan": "Standard"},
        {"subscriber_id": "DEMO-012", "full_name": "Elif Kaya", "snapshot_date": "2026-12-07", "last_login_at": "2026-11-28T08:15:00Z", "logins_last_30d": 2, "logins_prev_30d": 10, "usage_minutes_last_30d": 35, "subscription_started_at": "2026-07-11", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "Ücretli aboneliğimi sonlandırıp ücretsiz kullanıma geçmek istiyorum.", "subscription_plan": "Basic"},
        {"subscriber_id": "DEMO-013", "full_name": "Burak Demir", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-03T17:50:00Z", "logins_last_30d": 6, "logins_prev_30d": 11, "usage_minutes_last_30d": 120, "subscription_started_at": "2026-01-20", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "Rapor dışa aktarma sırasında zaman aşımı hatası alıyorum.", "subscription_plan": "Standard"},
        {"subscriber_id": "DEMO-014", "full_name": "İrem Şahin", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-07T09:10:00Z", "logins_last_30d": 24, "logins_prev_30d": 21, "usage_minutes_last_30d": 610, "subscription_started_at": "2025-01-05", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "", "subscription_plan": "Premium"},
        {"subscriber_id": "DEMO-015", "full_name": "Kaan Öztürk", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-05T19:25:00Z", "logins_last_30d": 14, "logins_prev_30d": 15, "usage_minutes_last_30d": 270, "subscription_started_at": "2025-11-30", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "", "subscription_plan": "Basic"},
        # logins_last_30d=0, logins_prev_30d=0, usage=0 -> last_login_at iki 30 günlük pencerenin dışında (73 gün önce)
        {"subscriber_id": "DEMO-016", "full_name": "Ayşe Aydın", "snapshot_date": "2026-12-07", "last_login_at": "2026-09-25T14:00:00Z", "logins_last_30d": 0, "logins_prev_30d": 0, "usage_minutes_last_30d": 0, "subscription_started_at": "2026-06-15", "payments_due_last_90d": 3, "late_payments_last_90d": 2, "latest_support_message": "Kart limitim güncellendi, geciken ödemeyi şimdi nasıl tamamlayabilirim?", "subscription_plan": "Basic"},
        {"subscriber_id": "DEMO-017", "full_name": "Onur Arslan", "snapshot_date": "2026-12-07", "last_login_at": "2026-11-25T13:30:00Z", "logins_last_30d": 1, "logins_prev_30d": 12, "usage_minutes_last_30d": 20, "subscription_started_at": "2026-02-28", "payments_due_last_90d": 3, "late_payments_last_90d": 1, "latest_support_message": "Otomatik yenilemeyi durdurmak ve hesabımı kapatmak istiyorum.", "subscription_plan": "Standard"},
        # Yeni abone (< 20 gün) -> payments_due_last_90d=0
        {"subscriber_id": "DEMO-018", "full_name": "Melis Polat", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-07T08:45:00Z", "logins_last_30d": 16, "logins_prev_30d": 0, "usage_minutes_last_30d": 340, "subscription_started_at": "2026-11-25", "payments_due_last_90d": 0, "late_payments_last_90d": 0, "latest_support_message": "Hoş geldiniz e-postasındaki başlangıç rehberi için teşekkürler.", "subscription_plan": "Standard"},
    ]


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def generate_all(seed: int = 42) -> dict[str, Any]:
    rng = np.random.default_rng(seed)

    demo_small_rows = _build_demo_small_rows()
    demo_small_path = PROJECT_ROOT / "data" / "examples" / "demo_subscribers_small.csv"
    _write_csv(demo_small_path, list(REQUIRED_COLUMNS), demo_small_rows)

    upload_1000_rows = _generate_upload_1000_rows(rng=rng)
    upload_1000_path = PROJECT_ROOT / "data" / "examples" / "subscribers_1000.csv"
    _write_csv(upload_1000_path, list(REQUIRED_COLUMNS), upload_1000_rows)

    bundle = generate_training_lifecycle_bundle(seed=seed)
    training_rows = bundle["rows"]
    training_path = PROJECT_ROOT / "data" / "training" / "subscribers_training.csv"
    _write_csv(training_path, list(REQUIRED_COLUMNS) + [LABEL_COLUMN], training_rows)

    val_small = validate_csv_file(demo_small_path, expect_label=False)
    val_1000 = validate_csv_file(upload_1000_path, expect_label=False)
    val_train = validate_csv_file(training_path, expect_label=True)

    if not (val_small.valid and val_1000.valid and val_train.valid):
        raise RuntimeError(
            f"Üretilen CSV doğrulaması başarısız: small={val_small}, 1000={val_1000}, train={val_train}"
        )

    # Yeniden abonelik örnekleri (PR açıklaması ve dokümantasyon için)
    by_sub: dict[str, list[dict[str, Any]]] = {}
    for row in training_rows:
        by_sub.setdefault(row["subscriber_id"], []).append(row)

    resub_examples: list[dict[str, Any]] = []
    for sub_id in bundle["resubscribed_ids"][:3]:
        snaps = by_sub[sub_id]
        resub_examples.append(
            {
                "subscriber_id": sub_id,
                "full_name": snaps[0]["full_name"],
                "snapshots": [
                    {
                        "snapshot_date": s["snapshot_date"],
                        "subscription_started_at": s["subscription_started_at"],
                        "subscription_plan": s["subscription_plan"],
                        "churned_next_30d": s[LABEL_COLUMN],
                    }
                    for s in snaps
                ],
            }
        )

    churn_positives = sum(int(r[LABEL_COLUMN]) for r in training_rows)
    churn_negatives = len(training_rows) - churn_positives
    metadata = {
        "seed": seed,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "datasets": {
            "demo_subscribers_small": {
                "path": str(demo_small_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
                "rows": len(demo_small_rows),
                "valid": val_small.valid,
            },
            "subscribers_1000": {
                "path": str(upload_1000_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
                "rows": len(upload_1000_rows),
                "support_messages": sum(1 for r in upload_1000_rows if r["latest_support_message"]),
                "null_last_login": sum(1 for r in upload_1000_rows if not r["last_login_at"]),
                "zero_payment_due": sum(1 for r in upload_1000_rows if int(r["payments_due_last_90d"]) == 0),
                "valid": val_1000.valid,
            },
            "subscribers_training": {
                "path": str(training_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
                "rows": len(training_rows),
                "unique_subscribers": len({r["subscriber_id"] for r in training_rows}),
                "churned_positive": churn_positives,
                "churned_negative": churn_negatives,
                "churned_rate": round(churn_positives / len(training_rows), 4),
                "resubscribed_subscribers": len(bundle["resubscribed_ids"]),
                "resubscribed_within_30d_subscribers": len(bundle["resubscribed_within_30d_ids"]),
                "plan_switched_subscribers": len(bundle["plan_switched_ids"]),
                "cancel_after_30d_subscribers": len(bundle["cancel_after_30d_ids"]),
                "resubscription_examples": resub_examples,
                "valid": val_train.valid,
            },
        },
    }

    meta_path = PROJECT_ROOT / "data" / "training" / "generation_metadata.json"
    meta_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description="Sentetik veri üretici")
    parser.add_argument("--seed", type=int, default=42, help="Rastgelelik tohumu (varsayılan: 42)")
    args = parser.parse_args()
    meta = generate_all(seed=args.seed)
    print(json.dumps(meta, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
