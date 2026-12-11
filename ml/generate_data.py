"""Sentetik abone verisi üreticisi (İlk Teslim: demo CSV, 1.000 satırlık CSV ve eğitim verisi).

Kullanım:
    python -m ml.generate_data --seed 42
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np

from ml.schema import LABEL_COLUMN, REQUIRED_COLUMNS, validate_csv_file

PROJECT_ROOT = Path(__file__).resolve().parent.parent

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


def _sigmoid(x: np.ndarray | float) -> np.ndarray | float:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -20.0, 20.0)))


def _build_synthetic_rows(
    rng: np.random.Generator,
    n_rows: int,
    id_prefix: str,
    base_snapshot: date,
    include_label: bool = False,
    multi_snapshot_subscribers: int = 0,
    support_msg_rate: float = 0.20,
    null_login_rate: float = 0.05,
    zero_payment_due_rate: float = 0.06,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    if multi_snapshot_subscribers > 0:
        unique_total = n_rows - multi_snapshot_subscribers
        sub_specs: list[tuple[int, date]] = []
        for idx in range(1, unique_total + 1):
            snap1 = base_snapshot - timedelta(days=int(rng.integers(35, 90)))
            sub_specs.append((idx, snap1))
            if idx <= multi_snapshot_subscribers:
                snap2 = snap1 + timedelta(days=int(rng.integers(32, 45)))
                if snap2 > base_snapshot:
                    snap2 = base_snapshot
                if snap2 == snap1:
                    snap2 = snap1 + timedelta(days=1)
                sub_specs.append((idx, snap2))
    else:
        sub_specs = [
            (idx, base_snapshot - timedelta(days=int(rng.integers(0, 5))))
            for idx in range(1, n_rows + 1)
        ]

    sub_profiles: dict[int, dict[str, Any]] = {}
    for sub_num, snap_dt in sub_specs:
        if sub_num not in sub_profiles:
            full_name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
            plan = str(rng.choice(["Basic", "Standard", "Premium"], p=[0.40, 0.38, 0.22]))
            tenure_base = int(rng.integers(15, 720))
            started_dt = snap_dt - timedelta(days=tenure_base)
            unobserved_risk = float(rng.normal(0.0, 0.85))
            sub_profiles[sub_num] = {
                "full_name": full_name,
                "plan": plan,
                "started_dt": started_dt,
                "unobserved_risk": unobserved_risk,
            }

    categories = list(SUPPORT_TEMPLATES.keys())

    for sub_num, snap_dt in sub_specs:
        prof = sub_profiles[sub_num]
        sub_id = f"{id_prefix}-{sub_num:04d}"
        started_dt: date = prof["started_dt"]
        if started_dt > snap_dt:
            started_dt = snap_dt - timedelta(days=10)
        tenure_days = max((snap_dt - started_dt).days, 1)

        segment = rng.choice(["healthy", "declining", "dormant", "payment_risk"], p=[0.48, 0.24, 0.14, 0.14])

        if segment == "healthy":
            logins_prev = int(rng.integers(8, 28))
            logins_last = int(np.clip(logins_prev + rng.integers(-3, 7), 4, 35))
            usage_mins = int(logins_last * rng.uniform(14, 32))
            days_ago = int(rng.integers(0, 6))
        elif segment == "declining":
            logins_prev = int(rng.integers(10, 24))
            logins_last = int(rng.integers(1, max(2, logins_prev // 2)))
            usage_mins = int(logins_last * rng.uniform(8, 20))
            days_ago = int(rng.integers(5, 18))
        elif segment == "dormant":
            logins_prev = int(rng.integers(3, 15))
            logins_last = int(rng.choice([0, 0, 1, 2]))
            usage_mins = int(logins_last * rng.uniform(5, 15))
            days_ago = int(rng.integers(15, 45))
        else:
            logins_prev = int(rng.integers(5, 18))
            logins_last = int(rng.integers(2, 12))
            usage_mins = int(logins_last * rng.uniform(10, 24))
            days_ago = int(rng.integers(2, 15))

        if logins_last == 0 or rng.random() < null_login_rate:
            last_login_str = ""
            effective_days_since_login = 35.0
        else:
            login_dt = datetime(
                snap_dt.year, snap_dt.month, snap_dt.day,
                int(rng.integers(6, 23)), int(rng.integers(0, 60)), 0,
                tzinfo=timezone.utc,
            ) - timedelta(days=days_ago)
            last_login_str = login_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            effective_days_since_login = float(days_ago)

        if rng.random() < zero_payment_due_rate:
            payments_due = 0
            late_payments = 0
        else:
            payments_due = int(rng.integers(1, 5))
            if segment == "payment_risk":
                late_payments = int(rng.integers(1, payments_due + 1))
            elif segment == "declining":
                late_payments = int(rng.choice([0, 0, 1], p=[0.6, 0.25, 0.15]))
                late_payments = min(late_payments, payments_due)
            else:
                late_payments = 1 if (rng.random() < 0.08 and payments_due >= 1) else 0

        if rng.random() < support_msg_rate:
            if segment == "payment_risk":
                cat = str(rng.choice(["Ödeme", "İptal Talebi"], p=[0.7, 0.3]))
            elif segment == "dormant":
                cat = str(rng.choice(["İptal Talebi", "Teknik Sorun", "Diğer"], p=[0.55, 0.30, 0.15]))
            elif segment == "declining":
                cat = str(rng.choice(["Teknik Sorun", "İptal Talebi", "Ödeme", "Diğer"], p=[0.40, 0.30, 0.15, 0.15]))
            else:
                cat = str(rng.choice(categories, p=[0.20, 0.20, 0.05, 0.55]))
            support_msg = str(rng.choice(SUPPORT_TEMPLATES[cat]))
        else:
            support_msg = ""

        row: dict[str, Any] = {
            "subscriber_id": sub_id,
            "full_name": prof["full_name"],
            "snapshot_date": snap_dt.isoformat(),
            "last_login_at": last_login_str,
            "logins_last_30d": logins_last,
            "logins_prev_30d": logins_prev,
            "usage_minutes_last_30d": usage_mins,
            "subscription_started_at": started_dt.isoformat(),
            "payments_due_last_90d": payments_due,
            "late_payments_last_90d": late_payments,
            "latest_support_message": support_msg,
            "subscription_plan": prof["plan"],
        }

        if include_label:
            late_rate = (late_payments / payments_due) if payments_due > 0 else 0.0
            login_drop = max(logins_prev - logins_last, 0) / max(logins_prev, 1)
            plan_offset = {"Basic": 0.25, "Standard": 0.0, "Premium": -0.35}[prof["plan"]]

            logit = (
                -1.35
                - 0.14 * min(logins_last, 20)
                + 1.35 * login_drop
                - 0.004 * min(usage_mins, 400)
                + 0.055 * min(effective_days_since_login, 40.0)
                + 1.75 * late_rate
                - 0.0018 * min(tenure_days, 600)
                + plan_offset
                + prof["unobserved_risk"]
            )
            prob = float(_sigmoid(logit))
            row[LABEL_COLUMN] = int(rng.binomial(1, prob))

        rows.append(row)

    return rows


def _build_demo_small_rows() -> list[dict[str, Any]]:
    """18 satırlık küçük demo CSV verisi (12 sütun, tüm uç durumlar dâhil)."""
    return [
        {"subscriber_id": "DEMO-001", "full_name": "Deniz Örnek", "snapshot_date": "2026-12-07", "last_login_at": "2026-11-23T14:10:00Z", "logins_last_30d": 1, "logins_prev_30d": 14, "usage_minutes_last_30d": 18, "subscription_started_at": "2026-03-10", "payments_due_last_90d": 3, "late_payments_last_90d": 1, "latest_support_message": "Aboneliğimi nasıl iptal edebilirim? Ay sonunda kartımdan çekim yapılmasını istemiyorum, lütfen onaylayın.", "subscription_plan": "Premium"},
        {"subscriber_id": "DEMO-002", "full_name": "Ece Yıldız", "snapshot_date": "2026-12-07", "last_login_at": "2026-11-26T09:30:00Z", "logins_last_30d": 2, "logins_prev_30d": 16, "usage_minutes_last_30d": 25, "subscription_started_at": "2025-11-15", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "Televizyondaki oynatma hatasından sonra oturum açılmadı, sorun çözülmezse üyeliği kapatacağım.", "subscription_plan": "Premium"},
        {"subscriber_id": "DEMO-003", "full_name": "Kerem Aksoy", "snapshot_date": "2026-12-07", "last_login_at": "2026-11-19T18:45:00Z", "logins_last_30d": 2, "logins_prev_30d": 11, "usage_minutes_last_30d": 30, "subscription_started_at": "2026-06-01", "payments_due_last_90d": 3, "late_payments_last_90d": 2, "latest_support_message": "Faturamda iki kez çekim yapılmış, iade edilmezse aboneliğimi iptal edeceğim.", "subscription_plan": "Standard"},
        {"subscriber_id": "DEMO-004", "full_name": "Derya Kılıç", "snapshot_date": "2026-12-07", "last_login_at": "", "logins_last_30d": 0, "logins_prev_30d": 9, "usage_minutes_last_30d": 0, "subscription_started_at": "2026-05-20", "payments_due_last_90d": 3, "late_payments_last_90d": 2, "latest_support_message": "", "subscription_plan": "Basic"},
        {"subscriber_id": "DEMO-005", "full_name": "Mert Karaca", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-02T11:20:00Z", "logins_last_30d": 5, "logins_prev_30d": 13, "usage_minutes_last_30d": 85, "subscription_started_at": "2026-02-14", "payments_due_last_90d": 3, "late_payments_last_90d": 1, "latest_support_message": "", "subscription_plan": "Standard"},
        {"subscriber_id": "DEMO-006", "full_name": "Arda Koç", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-01T20:00:00Z", "logins_last_30d": 6, "logins_prev_30d": 12, "usage_minutes_last_30d": 110, "subscription_started_at": "2026-11-05", "payments_due_last_90d": 0, "late_payments_last_90d": 0, "latest_support_message": "Yeni cihaz doğrulamasından sonra izleme listem yavaş açılıyor.", "subscription_plan": "Basic"},
        {"subscriber_id": "DEMO-007", "full_name": "Selin Doğan", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-04T16:15:00Z", "logins_last_30d": 7, "logins_prev_30d": 10, "usage_minutes_last_30d": 140, "subscription_started_at": "2025-09-01", "payments_due_last_90d": 3, "late_payments_last_90d": 1, "latest_support_message": "Kurumsal fatura PDF dosyasını nereden indirebilirim?", "subscription_plan": "Premium"},
        {"subscriber_id": "DEMO-008", "full_name": "Barış Erdem", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-07T10:05:00Z", "logins_last_30d": 22, "logins_prev_30d": 19, "usage_minutes_last_30d": 540, "subscription_started_at": "2024-10-12", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "Son güncellemedeki arayüz hızı çok iyi olmuş, teşekkürler.", "subscription_plan": "Premium"},
        {"subscriber_id": "DEMO-009", "full_name": "Canan Çelik", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-06T21:40:00Z", "logins_last_30d": 18, "logins_prev_30d": 16, "usage_minutes_last_30d": 410, "subscription_started_at": "2025-04-18", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "", "subscription_plan": "Standard"},
        {"subscriber_id": "DEMO-010", "full_name": "Zeynep Tekin", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-06T12:00:00Z", "logins_last_30d": 15, "logins_prev_30d": 14, "usage_minutes_last_30d": 320, "subscription_started_at": "2025-08-22", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "Standard pakete geçersem mevcut verilerim korunur mu?", "subscription_plan": "Basic"},
        {"subscriber_id": "DEMO-011", "full_name": "Emre Yılmaz", "snapshot_date": "2026-12-07", "last_login_at": "", "logins_last_30d": 0, "logins_prev_30d": 7, "usage_minutes_last_30d": 0, "subscription_started_at": "2026-04-03", "payments_due_last_90d": 3, "late_payments_last_90d": 1, "latest_support_message": "Uygulamaya giriş yapamıyorum, şifre sıfırlama bağlantısı gelmiyor.", "subscription_plan": "Standard"},
        {"subscriber_id": "DEMO-012", "full_name": "Elif Kaya", "snapshot_date": "2026-12-07", "last_login_at": "2026-11-28T08:15:00Z", "logins_last_30d": 2, "logins_prev_30d": 10, "usage_minutes_last_30d": 35, "subscription_started_at": "2026-07-11", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "Ücretli aboneliğimi sonlandırıp ücretsiz kullanıma geçmek istiyorum.", "subscription_plan": "Basic"},
        {"subscriber_id": "DEMO-013", "full_name": "Burak Demir", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-03T17:50:00Z", "logins_last_30d": 6, "logins_prev_30d": 11, "usage_minutes_last_30d": 120, "subscription_started_at": "2026-01-20", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "Rapor dışa aktarma sırasında zaman aşımı hatası alıyorum.", "subscription_plan": "Standard"},
        {"subscriber_id": "DEMO-014", "full_name": "İrem Şahin", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-07T09:10:00Z", "logins_last_30d": 24, "logins_prev_30d": 21, "usage_minutes_last_30d": 610, "subscription_started_at": "2025-01-05", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "", "subscription_plan": "Premium"},
        {"subscriber_id": "DEMO-015", "full_name": "Kaan Öztürk", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-05T19:25:00Z", "logins_last_30d": 14, "logins_prev_30d": 15, "usage_minutes_last_30d": 270, "subscription_started_at": "2025-11-30", "payments_due_last_90d": 3, "late_payments_last_90d": 0, "latest_support_message": "", "subscription_plan": "Basic"},
        {"subscriber_id": "DEMO-016", "full_name": "Ayşe Aydın", "snapshot_date": "2026-12-07", "last_login_at": "2026-12-02T14:00:00Z", "logins_last_30d": 8, "logins_prev_30d": 10, "usage_minutes_last_30d": 160, "subscription_started_at": "2026-06-15", "payments_due_last_90d": 3, "late_payments_last_90d": 2, "latest_support_message": "Kart limitim güncellendi, geciken ödemeyi şimdi nasıl tamamlayabilirim?", "subscription_plan": "Basic"},
        {"subscriber_id": "DEMO-017", "full_name": "Onur Arslan", "snapshot_date": "2026-12-07", "last_login_at": "2026-11-25T13:30:00Z", "logins_last_30d": 1, "logins_prev_30d": 12, "usage_minutes_last_30d": 20, "subscription_started_at": "2026-02-28", "payments_due_last_90d": 3, "late_payments_last_90d": 1, "latest_support_message": "Otomatik yenilemeyi durdurmak ve hesabımı kapatmak istiyorum.", "subscription_plan": "Standard"},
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
    base_snapshot = date(2026, 12, 7)

    demo_small_rows = _build_demo_small_rows()
    demo_small_path = PROJECT_ROOT / "data" / "examples" / "demo_subscribers_small.csv"
    _write_csv(demo_small_path, list(REQUIRED_COLUMNS), demo_small_rows)

    upload_1000_rows = _build_synthetic_rows(
        rng=rng,
        n_rows=1000,
        id_prefix="SUB",
        base_snapshot=base_snapshot,
        include_label=False,
        multi_snapshot_subscribers=0,
        support_msg_rate=0.18,
        null_login_rate=0.05,
        zero_payment_due_rate=0.06,
    )
    upload_1000_path = PROJECT_ROOT / "data" / "examples" / "subscribers_1000.csv"
    _write_csv(upload_1000_path, list(REQUIRED_COLUMNS), upload_1000_rows)

    training_rows = _build_synthetic_rows(
        rng=rng,
        n_rows=3000,
        id_prefix="TRN",
        base_snapshot=date(2026, 11, 5),
        include_label=True,
        multi_snapshot_subscribers=1000,
        support_msg_rate=0.22,
        null_login_rate=0.05,
        zero_payment_due_rate=0.06,
    )
    training_path = PROJECT_ROOT / "data" / "training" / "subscribers_training.csv"
    _write_csv(training_path, list(REQUIRED_COLUMNS) + [LABEL_COLUMN], training_rows)

    val_small = validate_csv_file(demo_small_path, expect_label=False)
    val_1000 = validate_csv_file(upload_1000_path, expect_label=False)
    val_train = validate_csv_file(training_path, expect_label=True)

    if not (val_small.valid and val_1000.valid and val_train.valid):
        raise RuntimeError(
            f"Üretilen CSV doğrulaması başarısız: small={val_small}, 1000={val_1000}, train={val_train}"
        )

    churn_positives = sum(int(r[LABEL_COLUMN]) for r in training_rows)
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
                "churned_rate": round(churn_positives / len(training_rows), 4),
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
