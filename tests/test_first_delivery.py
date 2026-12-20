"""İlk Teslim doğrulama testleri (tutarlılık, kronolojik dönemler, yeniden abonelik, çok satırlı CSV ve sızıntısız model)."""

from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import joblib
import pandas as pd

from ml.features import STRUCTURED_INPUT_COLUMNS
from ml.generate_data import (
    SubscriptionPeriod,
    active_plan_on,
    compute_churn_label,
    derive_login_metrics,
    generate_training_lifecycle_bundle,
)
from ml.schema import (
    MAX_CSV_BYTES,
    REQUIRED_COLUMNS,
    parse_csv_records,
    validate_csv_file,
    validate_subscriber_row,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _parse_utc_date(value: str) -> date:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text).astimezone(timezone.utc).date()


def _base_valid_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "subscriber_id": "TST-001",
        "full_name": "Deneme Bir",
        "snapshot_date": "2026-12-07",
        "last_login_at": "2026-12-03T15:00:00Z",
        "logins_last_30d": 4,
        "logins_prev_30d": 12,
        "usage_minutes_last_30d": 95,
        "subscription_started_at": "2026-03-10",
        "payments_due_last_90d": 3,
        "late_payments_last_90d": 1,
        "latest_support_message": "",
        "subscription_plan": "Premium",
    }
    row.update(overrides)
    return row


def test_demo_small_csv_meets_first_delivery_requirements() -> None:
    small_path = PROJECT_ROOT / "data" / "examples" / "demo_subscribers_small.csv"
    res = validate_csv_file(small_path, expect_label=False)

    assert res.valid
    assert 10 <= res.valid_rows <= 20
    assert small_path.stat().st_size <= MAX_CSV_BYTES

    with small_path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        assert tuple(reader.fieldnames or ()) == REQUIRED_COLUMNS
        rows = list(reader)

    assert len({r["subscription_plan"] for r in rows}) == 3
    assert any(not r["last_login_at"] for r in rows)
    assert any(not r["latest_support_message"] for r in rows)
    assert any(r["latest_support_message"] for r in rows)
    assert any(int(r["payments_due_last_90d"]) == 0 for r in rows)
    assert any("," in r["latest_support_message"] for r in rows)


def test_1000_upload_and_training_csv_valid() -> None:
    upload_path = PROJECT_ROOT / "data" / "examples" / "subscribers_1000.csv"
    train_path = PROJECT_ROOT / "data" / "training" / "subscribers_training.csv"

    res_upload = validate_csv_file(upload_path, expect_label=False)
    res_train = validate_csv_file(train_path, expect_label=True)

    assert res_upload.valid and res_upload.valid_rows == 1000
    assert res_train.valid and res_train.valid_rows >= 1000

    train_df = pd.read_csv(train_path)
    assert set(train_df["churned_next_30d"].unique()) == {0, 1}


def test_last_login_and_usage_consistency_across_all_generated_csvs() -> None:
    csv_paths = [
        (PROJECT_ROOT / "data" / "examples" / "demo_subscribers_small.csv", False),
        (PROJECT_ROOT / "data" / "examples" / "subscribers_1000.csv", False),
        (PROJECT_ROOT / "data" / "training" / "subscribers_training.csv", True),
    ]
    for path, expect_label in csv_paths:
        res = validate_csv_file(path, expect_label=expect_label)
        assert res.valid, f"{path} doğrulama hatası verdi: {res.errors[:3]}"

        with path.open("r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                snap_dt = date.fromisoformat(row["snapshot_date"])
                logins_last = int(row["logins_last_30d"])
                logins_prev = int(row["logins_prev_30d"])
                usage = int(row["usage_minutes_last_30d"])

                if logins_last == 0:
                    assert usage == 0

                if row["last_login_at"]:
                    days_ago = (snap_dt - _parse_utc_date(row["last_login_at"])).days
                    if logins_last > 0:
                        assert 0 <= days_ago <= 29
                    elif logins_prev > 0:
                        assert 30 <= days_ago <= 59
                    else:
                        assert days_ago >= 60

    # Tutarsız satırların reddedildiğini doğrula
    assert validate_subscriber_row(
        _base_valid_row(logins_last_30d=3, last_login_at="2026-10-20T12:00:00Z"),
        row_num=2,
    )
    assert validate_subscriber_row(
        _base_valid_row(logins_last_30d=0, logins_prev_30d=4, usage_minutes_last_30d=0, last_login_at="2026-12-01T12:00:00Z"),
        row_num=2,
    )
    assert validate_subscriber_row(
        _base_valid_row(logins_last_30d=0, logins_prev_30d=0, usage_minutes_last_30d=0, last_login_at="2026-11-01T12:00:00Z"),
        row_num=2,
    )
    assert validate_subscriber_row(
        _base_valid_row(logins_last_30d=0, logins_prev_30d=5, usage_minutes_last_30d=25, last_login_at=""),
        row_num=2,
    )


def test_chronological_periods_active_snapshots_and_resubscription() -> None:
    bundle = generate_training_lifecycle_bundle(seed=42)
    rows = bundle["rows"]
    sub_periods: dict[str, list[SubscriptionPeriod]] = bundle["subscriber_periods"]

    assert len(rows) == 3000
    assert len(sub_periods) == 2000
    assert len(bundle["resubscribed_ids"]) >= 50
    assert len(bundle["resubscribed_within_30d_ids"]) >= 10
    assert len(bundle["plan_switched_ids"]) >= 20

    # Dönemlerin çakışmadığını ve kronolojik olduğunu doğrula
    for sub_id, periods in sub_periods.items():
        for i, period in enumerate(periods):
            if period.subscription_end_date is not None:
                assert period.subscription_started_at < period.subscription_end_date
                if period.resubscription_date is not None:
                    assert period.subscription_end_date < period.resubscription_date
            if i > 0:
                prev = periods[i - 1]
                assert prev.subscription_end_date is not None
                assert prev.subscription_end_date < period.subscription_started_at

    # Her kayıt aktif bir dönemde olmalı; yeniden abonelikte kimlik/ad korunup başlangıç güncellenmeli
    rows_by_sub: dict[str, list[dict[str, object]]] = {}
    for r in rows:
        sub_id = str(r["subscriber_id"])
        rows_by_sub.setdefault(sub_id, []).append(r)
        snap_dt = date.fromisoformat(str(r["snapshot_date"]))
        started_dt = date.fromisoformat(str(r["subscription_started_at"]))
        matching = [
            p
            for p in sub_periods[sub_id]
            if p.subscription_started_at == started_dt
            and p.subscription_started_at <= snap_dt
            and (p.subscription_end_date is None or snap_dt < p.subscription_end_date)
        ]
        assert len(matching) == 1, f"{sub_id} için {snap_dt} tarihinde aktif dönem bulunamadı!"

    # Ayrılıp yeniden abone olan müşteride kimlik/ad sabit, başlangıç tarihi yeni, geçmiş etiket = 1
    sample_resub_id = bundle["resubscribed_within_30d_ids"][0]
    snaps = sorted(rows_by_sub[sample_resub_id], key=lambda x: str(x["snapshot_date"]))
    assert len(snaps) == 2
    assert snaps[0]["subscriber_id"] == snaps[1]["subscriber_id"]
    assert snaps[0]["full_name"] == snaps[1]["full_name"]
    assert snaps[0]["subscription_started_at"] != snaps[1]["subscription_started_at"]
    assert snaps[0]["churned_next_30d"] == 1


def test_churn_labeling_edge_rules_and_incomplete_followup() -> None:
    obs_end = date(2026, 12, 7)

    # 1) Ücretli paket değişikliği tek başına churn oluşturmaz
    p_switch = SubscriptionPeriod(
        subscription_period_id="P-SW",
        subscriber_id="TST-SW",
        full_name="Paket Değişen",
        subscription_started_at=date(2026, 3, 1),
        subscription_end_date=None,
        plan_history=[(date(2026, 3, 1), "Basic"), (date(2026, 10, 10), "Premium")],
    )
    assert active_plan_on(p_switch, date(2026, 10, 1)) == "Basic"
    assert active_plan_on(p_switch, date(2026, 10, 15)) == "Premium"
    assert compute_churn_label(p_switch, date(2026, 10, 1), obs_end) == 0

    # 2) İptal talebi verilmiş ama ücretli abonelik 30 gün içinde bitmemiş -> 0
    p_cancel_late = SubscriptionPeriod(
        subscription_period_id="P-CL",
        subscriber_id="TST-CL",
        full_name="Geç Biten",
        subscription_started_at=date(2026, 3, 1),
        subscription_end_date=date(2026, 11, 15),
        cancel_requested_at=date(2026, 9, 28),
        plan_history=[(date(2026, 3, 1), "Standard")],
    )
    assert compute_churn_label(p_cancel_late, date(2026, 10, 1), obs_end) == 0

    # 3) 30 gün içinde ayrılıp yeniden abone olan müşteride geçmiş dönem etiketi 1 kalır
    p_resub_1 = SubscriptionPeriod(
        subscription_period_id="P-R1",
        subscriber_id="TST-RS",
        full_name="Yeniden Abone",
        subscription_started_at=date(2026, 3, 1),
        subscription_end_date=date(2026, 10, 15),
        resubscription_date=date(2026, 10, 25),
        plan_history=[(date(2026, 3, 1), "Basic")],
    )
    assert compute_churn_label(p_resub_1, date(2026, 10, 1), obs_end) == 1

    # 4) Aktif olmayan tarihte ve 30 günlük takibi tamamlanmamış aktif kayıtta None döner
    assert compute_churn_label(p_resub_1, date(2026, 10, 20), obs_end) is None
    assert compute_churn_label(p_switch, date(2026, 11, 20), obs_end) is None


def test_multiline_csv_physical_line_numbers_and_duplicate_isolation(tmp_path: Path) -> None:
    header = ",".join(REQUIRED_COLUMNS)
    row1 = (
        'M001,Deniz Örnek,2026-12-07,2026-12-03T15:00:00Z,4,12,95,'
        '2026-03-10,3,1,"İlk satır mesaj\nİkinci satır devamı",Premium'
    )
    # Fiziksel satır 4'te geçersiz kayıt (late=5 > due=3, aynı zamanda M002/2026-12-07)
    row2_invalid = (
        "M002,Ece Yıldız,2026-12-07,2026-12-03T15:00:00Z,4,12,95,"
        "2026-03-10,3,5,,Standard"
    )
    # Fiziksel satır 5'te geçerli M002/2026-12-07: önceki geçersiz satır bunu duplicate yapmamalı!
    row3_valid_same_key = (
        "M002,Ece Yıldız,2026-12-07,2026-12-03T15:00:00Z,4,12,95,"
        "2026-03-10,3,1,,Standard"
    )
    # Fiziksel satır 6'da geçersiz kayıt (logins=0 ama usage=20)
    row4_invalid = (
        "M003,Kerem Aksoy,2026-12-07,,0,5,20,"
        "2026-03-10,3,0,,Basic"
    )

    csv_path = tmp_path / "multiline_and_errors.csv"
    csv_path.write_text(
        "\n".join([header, row1, row2_invalid, row3_valid_same_key, row4_invalid]) + "\n",
        encoding="utf-8",
    )

    _, parsed = parse_csv_records(csv_path)
    assert parsed[0][0] == 2
    assert parsed[0][1][10] == "İlk satır mesaj\nİkinci satır devamı"
    assert parsed[1][0] == 4
    assert parsed[2][0] == 5
    assert parsed[3][0] == 6

    res = validate_csv_file(csv_path, expect_label=False)
    assert res.valid_rows == 2
    assert res.rejected_rows == 2
    assert [e.row for e in res.errors] == [4, 6]
    assert all("Yinelenen" not in e.message for e in res.errors)

    # Bozuk CSV biçimi (kapatılmamış tırnak) invalid_csv ile reddedilmeli
    malformed_path = tmp_path / "malformed.csv"
    malformed_path.write_text(
        header + '\nM001,Deniz Örnek,2026-12-07,,1,1,10,2026-03-10,1,0,"kapanmayan tirnak,Premium\n',
        encoding="utf-8",
    )
    malformed_res = validate_csv_file(malformed_path, expect_label=False)
    assert malformed_res.valid is False
    assert malformed_res.code == "invalid_csv"


def test_cross_snapshot_login_history_consistency() -> None:
    bundle = generate_training_lifecycle_bundle(seed=42)
    sub_periods = bundle["subscriber_periods"]
    sub_events = bundle["subscriber_login_events"]

    # 1) Ortak giriş olayları her zaman abonenin aktif ücretli bir döneminin içinde olmalı
    for sub_id, events in sub_events.items():
        periods = sub_periods[sub_id]
        for ev in events:
            ev_date = ev.timestamp_utc.date()
            assert any(
                p.subscription_started_at <= ev_date
                and (p.subscription_end_date is None or ev_date < p.subscription_end_date)
                for p in periods
            ), f"{sub_id} için aktif olmayan tarihte giriş olayı üretildi: {ev_date}"

    # 2) Her satırın giriş sayıları ve kullanım süresi ortak olay geçmişinden birebir türemeli
    for row in bundle["rows"]:
        sub_id = str(row["subscriber_id"])
        snap_dt = date.fromisoformat(str(row["snapshot_date"]))
        track = bool(row["last_login_at"])
        derived = derive_login_metrics(sub_events[sub_id], snap_dt, track_last_login=track)
        assert row["logins_last_30d"] == derived["logins_last_30d"]
        assert row["logins_prev_30d"] == derived["logins_prev_30d"]
        assert row["usage_minutes_last_30d"] == derived["usage_minutes_last_30d"]
        if track:
            assert row["last_login_at"] == derived["last_login_at"]

    # 3) Üretilen CSV dosyasında aynı müşterinin kayıtları arasında son giriş geriye gitmemeli
    #    ve bilinen önceki girişler sonraki kaydın ilgili penceresinde yer almalı
    train_path = PROJECT_ROOT / "data" / "training" / "subscribers_training.csv"
    with train_path.open("r", encoding="utf-8") as f:
        csv_rows = list(csv.DictReader(f))

    by_sub: dict[str, list[dict[str, str]]] = {}
    for r in csv_rows:
        by_sub.setdefault(r["subscriber_id"], []).append(r)

    assert "TRN-0020" in by_sub
    for sub_id, snaps in by_sub.items():
        if len(snaps) < 2:
            continue
        snaps_sorted = sorted(snaps, key=lambda x: x["snapshot_date"])
        s1, s2 = snaps_sorted[0], snaps_sorted[1]
        snap1_dt = date.fromisoformat(s1["snapshot_date"])
        snap2_dt = date.fromisoformat(s2["snapshot_date"])

        if s1["last_login_at"]:
            assert s2["last_login_at"], f"{sub_id}: ilk kayıtta bilinen last_login_at ikinci kayıtta kayboldu"
            t1 = datetime.fromisoformat(s1["last_login_at"].replace("Z", "+00:00"))
            t2 = datetime.fromisoformat(s2["last_login_at"].replace("Z", "+00:00"))
            assert t2 >= t1, f"{sub_id}: last_login_at geriye gitti ({t1} -> {t2})"

            d1 = t1.astimezone(timezone.utc).date()
            days_from_s2 = (snap2_dt - d1).days
            if 0 <= days_from_s2 <= 29:
                assert int(s2["logins_last_30d"]) >= 1
                assert int(s2["usage_minutes_last_30d"]) > 0
            elif 30 <= days_from_s2 <= 59:
                assert int(s2["logins_prev_30d"]) >= 1

        if (snap2_dt - snap1_dt).days == 30:
            assert int(s2["logins_prev_30d"]) == int(s1["logins_last_30d"])


def test_baseline_metrics_disjoint_splits_and_untouched_test_split() -> None:
    metrics_path = PROJECT_ROOT / "ml" / "artifacts" / "baseline_metrics.json"
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))

    assert metrics["held_out_test_evaluated"] is False
    dummy_auc = metrics["validation_metrics"]["DummyClassifier"]["roc_auc"]
    logreg_auc = metrics["validation_metrics"]["LogisticRegression"]["roc_auc"]

    assert dummy_auc == 0.5
    assert logreg_auc > 0.75

    # Eğitim/doğrulama/test bölmelerinde abone çakışması olmadığını doğrula
    train_df = pd.read_csv(PROJECT_ROOT / "data" / "training" / "subscribers_training.csv", keep_default_na=False)
    from ml.train_baseline import _grouped_stratified_split

    tr, va, te = _grouped_stratified_split(train_df, seed=42)
    tr_ids = set(tr["subscriber_id"])
    va_ids = set(va["subscriber_id"])
    te_ids = set(te["subscriber_id"])
    assert tr_ids.isdisjoint(va_ids)
    assert tr_ids.isdisjoint(te_ids)
    assert va_ids.isdisjoint(te_ids)
    assert len(tr_ids) + len(va_ids) + len(te_ids) == train_df["subscriber_id"].nunique()


def test_baseline_model_has_zero_leakage() -> None:
    model_path = PROJECT_ROOT / "ml" / "artifacts" / "baseline_model.joblib"
    artifact = joblib.load(model_path)
    pipe = artifact["pipeline"]

    sample_a = _base_valid_row(subscriber_id="TST-001", full_name="Deneme Bir", latest_support_message="")
    sample_b = _base_valid_row(
        subscriber_id="TST-999",
        full_name="Farklı İsim",
        latest_support_message="Aboneliğimi hemen iptal etmek istiyorum!",
    )

    df = pd.DataFrame(
        [
            {col: sample_a[col] for col in STRUCTURED_INPUT_COLUMNS},
            {col: sample_b[col] for col in STRUCTURED_INPUT_COLUMNS},
        ]
    )
    probs = pipe.predict_proba(df)[:, 1]
    assert probs[0] == probs[1]


def test_schema_hardening_all_14_contract_controls(tmp_path: Path) -> None:
    # CSV-01..03: Sıkı YYYY-MM-DD biçimi (kompakt tarih ve ISO hafta reddedilir)
    assert validate_subscriber_row(_base_valid_row(snapshot_date="20261207"), row_num=2)
    assert validate_subscriber_row(_base_valid_row(snapshot_date="2026-W50-1"), row_num=2)
    assert validate_subscriber_row(_base_valid_row(subscription_started_at="20260310"), row_num=2)

    # CSV-05..08: INT32 üst sınırı, Arap rakamı, üst simge '²' ve 5000 basamaklı sayı
    overflow_errs = validate_subscriber_row(_base_valid_row(payments_due_last_90d="2147483648"), row_num=2)
    assert any("2.147.483.647" in e.message for e in overflow_errs)
    assert validate_subscriber_row(_base_valid_row(logins_last_30d="١٢"), row_num=2)
    assert validate_subscriber_row(_base_valid_row(logins_last_30d="²"), row_num=2)
    huge_errs = validate_subscriber_row(_base_valid_row(usage_minutes_last_30d="9" * 5000), row_num=2)
    assert any("2.147.483.647" in e.message for e in huge_errs)
    # Baştaki sıfırlarla 5000 karakterlik geçerli sayaç kabul edilmeli
    assert not validate_subscriber_row(_base_valid_row(logins_last_30d=("0" * 4999) + "4"), row_num=2)

    # CSV-09: 0001 tarihli UTC taşması çökmeden satır hatasına döner
    utc_overflow_errs = validate_subscriber_row(
        _base_valid_row(last_login_at="0001-01-01T00:00:00+05:00"), row_num=2
    )
    assert any("last_login_at" in e.message for e in utc_overflow_errs)

    # CSV-10: NUL karakteri reddedilir
    nul_errs = validate_subscriber_row(_base_valid_row(full_name="Deniz\x00Örnek"), row_num=2)
    assert any("NUL" in e.message for e in nul_errs)

    header = ",".join(REQUIRED_COLUMNS)

    # CSV-11: Tekrarlanan başlık reddedilir
    dup_hdr_path = tmp_path / "dup_header.csv"
    dup_hdr_path.write_text(
        f"{header},subscriber_id\nA1,Ad,2026-12-07,,0,1,0,2026-03-01,1,0,,Basic,A1\n",
        encoding="utf-8",
    )
    dup_res = validate_csv_file(dup_hdr_path)
    assert dup_res.valid is False
    assert dup_res.code == "duplicate_columns"
    assert dup_res.duplicate_columns == ["subscriber_id"]

    # CSV-12: Boş başlık reddedilir (13. sütun)
    empty_hdr_path = tmp_path / "empty_header.csv"
    empty_hdr_path.write_text(
        f"{header},\nA1,Ad,2026-12-07,,0,1,0,2026-03-01,1,0,,Basic,\n",
        encoding="utf-8",
    )
    empty_res = validate_csv_file(empty_hdr_path)
    assert empty_res.valid is False
    assert empty_res.code == "empty_column_headers"
    assert empty_res.empty_column_positions == [13]

    # CSV-04, CSV-13, CSV-14: UTF-8 BOM, sondaki boş satırlar yok sayılır, ortadaki boş satır reddedilir,
    # geçersiz kompakt tarihli ilk satır aynı anahtarlı geçerli ikinci satırı engellemez
    bom_path = tmp_path / "bom_and_blanks.csv"
    bom_content = "\n".join(
        [
            header,
            "K001,Deniz,20261207,2026-12-03T15:00:00Z,4,12,95,2026-03-10,3,1,,Premium",
            "",
            "K001,Deniz,2026-12-07,2026-12-03T15:00:00Z,4,12,95,2026-03-10,3,1,,Premium",
            "K001,Deniz,2026-12-07,2026-12-03T15:00:00Z,4,12,95,2026-03-10,3,1,,Premium",
            "",
            "   ",
        ]
    ) + "\n"
    bom_path.write_bytes(b"\xef\xbb\xbf" + bom_content.encode("utf-8"))
    bom_res = validate_csv_file(bom_path)
    assert bom_res.total_rows == 4
    assert bom_res.valid_rows == 1
    assert bom_res.rejected_rows == 3
    error_rows = {e.row: e.message for e in bom_res.errors}
    assert 2 in error_rows and "YYYY-MM-DD" in error_rows[2]
    assert 3 in error_rows and "boş" in error_rows[3].lower()
    assert 5 in error_rows and "Yinelenen" in error_rows[5]
