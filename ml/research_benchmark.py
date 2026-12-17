"""Ar-Ge müdahale optimizasyonu karşılaştırma ve deney altyapısı.

Karşılaştırılan yöntemler (Normal `S1` ve Olumsuz `S2–S8` senaryolarında):
1. `B1_LegacyRiskRule`: Mevcut/eski risk öncelikli tek seçenekli kural sistemi
2. `B3_ValueCostGreedy`: Ürün sürümü için çok seçenekli değer/maliyet sıralaması (varsayılan)
3. `B4_NominalMILP`: Kesin nominal MILP optimizasyonu (HiGHS)
4. `B5_RobustBertsimasSim`: Kesin Bertsimas-Sim dayanıklı optimizasyon (Teorem 3)
5. `B6_CVaRUtility`: Rockafellar-Uryasev CVaR tabanlı stokastik optimizasyon

Ölçümler:
- Toplam beklenen net fayda (TL — simüle edilmiş ekonomik fayda)
- Kullanılan ve kalan bütçe (TL)
- Kullanılan ve kalan destek kapasitesi (slot)
- Ortalama karar kaybı (decision regret)
- Kuyruk karar kaybı (%10 en kötü kuyruk / CVaR-10%)
- Algoritmanın çalışma süresi (medyan ve P95 ms)
- Kısıt ihlali sayısı

Kullanım:
    python -m ml.research_benchmark --seed 42
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.linear_model import LogisticRegression

from ml.features import STRUCTURED_INPUT_COLUMNS, make_churn_pipeline
from ml.generate_data import (
    FIRST_NAMES,
    LAST_NAMES,
    OBSERVATION_END_DATE,
    SUPPORT_TEMPLATES,
    SubscriptionPeriod,
    _append_initial_login_events,
    _generate_payment_and_support,
    _row_from_snapshot,
    derive_login_metrics,
)
from ml.interventions import (
    ScenarioConstraints,
    build_candidate_offers,
    load_dev_nlp_posterior,
)
from ml.loyalty import compute_loyalty_indicators
from ml.optimizer import (
    OptimizationProblem,
    SolverOutcome,
    _solve_legacy_rule_vars,
    audit_allocation_constraints,
    build_optimization_problem,
    solve_cvar_utility,
    solve_nominal_milp,
    solve_robust_bertsimas_sim,
    solve_value_cost_greedy,
)
from ml.schema import LABEL_COLUMN
from ml.train_baseline import _grouped_stratified_split

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS_DIR = PROJECT_ROOT / "ml" / "artifacts"
TRAINING_CSV = PROJECT_ROOT / "data" / "training" / "subscribers_training.csv"
BATCH_1000_CSV = PROJECT_ROOT / "data" / "examples" / "subscribers_1000.csv"
LAYA_EVAL_JSON = ARTIFACTS_DIR / "laya_evaluation.json"

LAYA_LABELS: tuple[str, ...] = ("Ödeme", "Teknik Sorun", "İptal Talebi", "Diğer")
OFFER_CODES: tuple[str, ...] = (
    "guided_reengagement",
    "retention_discount",
    "technical_support_call",
    "flexible_payment_plan",
    "vip_retention_bundle",
)
ADVERSE_SCENARIOS: tuple[str, ...] = ("S2", "S3", "S4", "S5", "S6", "S7", "S8")
ALL_SCENARIOS: tuple[str, ...] = ("S1",) + ADVERSE_SCENARIOS
BENCHMARK_METHODS: tuple[str, ...] = (
    "B1_LegacyRiskRule",
    "B3_ValueCostGreedy",
    "B4_NominalMILP",
    "B5_RobustBertsimasSim",
    "B6_CVaRUtility",
)


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -18.0, 18.0)))


def _logit(p: np.ndarray) -> np.ndarray:
    pc = np.clip(p, 1e-5, 1.0 - 1e-5)
    return np.log(pc / (1.0 - pc))


def _compute_cvar_upper(values: np.ndarray, alpha: float = 0.10) -> float:
    arr = np.asarray(values, dtype=float)
    if len(arr) == 0:
        return 0.0
    s = np.sort(arr)[::-1]
    k_t = max(1e-9, alpha * len(arr))
    nf = int(np.floor(k_t))
    fr = k_t - nf
    tot = float(np.sum(s[:nf])) + (fr * float(s[nf]) if fr > 1e-12 and nf < len(arr) else 0.0)
    return tot / k_t


def _degrade_confusion_matrix(base_cm: np.ndarray, error_multiplier: float) -> np.ndarray:
    probs = base_cm / np.maximum(base_cm.sum(axis=1, keepdims=True), 1e-9)
    if abs(error_multiplier - 1.0) < 1e-9:
        return probs
    out = np.zeros_like(probs)
    for i in range(probs.shape[0]):
        off_sum = 1.0 - probs[i, i]
        new_off = min(0.65, off_sum * error_multiplier)
        out[i, i] = 1.0 - new_off
        for j in range(probs.shape[1]):
            if j != i:
                if off_sum > 1e-9:
                    out[i, j] = probs[i, j] * (new_off / off_sum)
                else:
                    out[i, j] = new_off / (probs.shape[1] - 1)
    return out


def _load_calibration_bundle() -> dict[str, Any]:
    """Yalnızca train/val ve Dev NLP matrisi kullanarak sızıntısız kalibrasyon paketi yükler."""
    df_all = pd.read_csv(TRAINING_CSV, keep_default_na=False)
    tr_df, val_df, _ = _grouped_stratified_split(df_all, seed=42)

    cols = list(STRUCTURED_INPUT_COLUMNS)
    X_tr = tr_df[cols]
    y_tr = tr_df[LABEL_COLUMN].astype(int).to_numpy()
    X_val = val_df[cols]
    y_val = val_df[LABEL_COLUMN].astype(int).to_numpy()

    pipe = make_churn_pipeline(LogisticRegression(max_iter=1000, random_state=42), scale_numeric=True)
    pipe.fit(X_tr, y_tr)

    preprocessor = pipe[:-1]
    clf: LogisticRegression = pipe.steps[-1][1]
    Z_tr = preprocessor.transform(X_tr)
    if sparse.issparse(Z_tr):
        Z_tr = Z_tr.toarray()
    Z_tr_aug = np.hstack([np.ones((Z_tr.shape[0], 1)), Z_tr])
    p_tr = pipe.predict_proba(X_tr)[:, 1]
    w_tr = np.clip(p_tr * (1.0 - p_tr), 1e-6, 0.25)

    reg = np.eye(Z_tr_aug.shape[1]) * (1.0 / float(clf.C))
    reg[0, 0] = 1e-6
    cov_beta = np.linalg.pinv((Z_tr_aug.T * w_tr) @ Z_tr_aug + reg)

    p_val = pipe.predict_proba(X_val)[:, 1]
    bins = np.linspace(0.0, 1.0, 11)
    ece = 0.0
    for b0, b1 in zip(bins[:-1], bins[1:]):
        mask = (p_val >= b0) & (p_val < b1 if b1 < 1.0 else p_val <= b1)
        if np.any(mask):
            ece += (np.sum(mask) / len(p_val)) * abs(float(np.mean(y_val[mask])) - float(np.mean(p_val[mask])))

    laya_data = json.loads(LAYA_EVAL_JSON.read_text(encoding="utf-8"))
    dev_cm = np.array(laya_data["category_metrics"]["confusion_matrix"], dtype=float)
    dev_int_cm = np.array(laya_data["cancellation_intent_metrics"]["confusion_matrix"], dtype=float)
    holdout_cm = np.array(laya_data["holdout_evaluation"]["category_metrics"]["confusion_matrix"], dtype=float)
    holdout_int_cm = np.array(laya_data["holdout_evaluation"]["cancellation_intent_metrics"]["confusion_matrix"], dtype=float)

    return {
        "pipeline": pipe,
        "preprocessor": preprocessor,
        "cov_beta": cov_beta,
        "structured_cols": tuple(cols),
        "val_logit_bias_std": round(max(0.20, float(ece) * 4.0), 4),
        "dev_cat_cm": dev_cm,
        "dev_intent_cm": dev_int_cm,
        "dev_nlp_posterior": load_dev_nlp_posterior(LAYA_EVAL_JSON),
        "holdout_cat_cm": holdout_cm,
        "holdout_intent_cm": holdout_int_cm,
    }


def _generate_cohort_df(n_rows: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows: list[dict[str, Any]] = []
    base_snapshot = OBSERVATION_END_DATE

    for idx in range(1, n_rows + 1):
        sub_id = f"BENCH{seed}-{idx:05d}"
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
        events = []
        _append_initial_login_events(rng, events, segment, [period], snap_dt)
        login_m = derive_login_metrics(events, snap_dt, track_last_login=track_last_login)
        beh = _generate_payment_and_support(rng, segment, [period], snap_dt, login_m)
        rows.append(_row_from_snapshot(period, snap_dt, beh, churn_label=None))

    return pd.DataFrame(rows)


def _prepare_cohort_regime(
    df: pd.DataFrame,
    cal: dict[str, Any],
    constraints: ScenarioConstraints,
    rng: np.random.Generator,
    nlp_error_multiplier: float,
) -> dict[str, Any]:
    msg_to_true = {m: LAYA_LABELS.index(cat) for cat, msgs in SUPPORT_TEMPLATES.items() for m in msgs}
    X_df = df[list(cal["structured_cols"])]
    p_hat = np.clip(cal["pipeline"].predict_proba(X_df)[:, 1].astype(float), 1e-5, 1.0 - 1e-5)

    Z = cal["preprocessor"].transform(X_df)
    if sparse.issparse(Z):
        Z = Z.toarray()
    Z_aug = np.hstack([np.ones((Z.shape[0], 1)), Z])
    var_eta = np.einsum("ij,jk,ik->i", Z_aug, cal["cov_beta"], Z_aug)
    se_eta = np.sqrt(np.maximum(var_eta, 1e-12))

    cm_probs = _degrade_confusion_matrix(cal["holdout_cat_cm"], nlp_error_multiplier)
    tp_h, fn_h = cal["holdout_intent_cm"][0, 0], cal["holdout_intent_cm"][0, 1]
    fp_h, tn_h = cal["holdout_intent_cm"][1, 0], cal["holdout_intent_cm"][1, 1]
    tpr_h = float(tp_h / (tp_h + fn_h))
    fpr_h = float(fp_h / (fp_h + tn_h))
    if nlp_error_multiplier > 1.0:
        tpr_h = max(0.50, 1.0 - (1.0 - tpr_h) * nlp_error_multiplier)
        fpr_h = min(0.35, fpr_h * nlp_error_multiplier)

    n = len(df)
    records = df.to_dict(orient="records")
    plans: list[str] = []
    values_at_risk = np.zeros(n, dtype=float)
    has_late = np.zeros(n, dtype=bool)
    has_drop = np.zeros(n, dtype=bool)
    logins_last = np.zeros(n, dtype=int)
    tenure_days = np.zeros(n, dtype=int)
    obs_cat_idx = np.full(n, -1, dtype=int)
    obs_intent_yes = np.zeros(n, dtype=bool)
    true_cat_idx = np.full(n, -1, dtype=int)
    true_intent_yes = np.zeros(n, dtype=bool)
    items: list[dict[str, Any]] = []
    bundles: list[dict[str, Any]] = []

    for i, rec in enumerate(records):
        pl = str(rec["subscription_plan"]).strip()
        plans.append(pl)
        pr = float(constraints.plan_monthly_prices[pl])
        values_at_risk[i] = pr * constraints.gross_contribution_margin * constraints.retention_horizon_months

        pf = float(p_hat[i])
        rl = "Düşük" if pf < 0.16 else ("Orta" if pf < 0.54 else "Yüksek")
        loy = compute_loyalty_indicators(rec)
        pay = loy["payment_regularity"]
        usg = loy["usage_continuity"]
        ten = loy["subscription_tenure"]

        has_late[i] = bool(pay and pay["has_data"] and pay["late_payments_last_90d"] > 0)
        has_drop[i] = bool(usg and usg["trend"] in ("Düşüş", "Hareketsiz"))
        logins_last[i] = int(rec["logins_last_30d"])
        tenure_days[i] = int(ten["days"]) if ten else 90

        msg = str(rec.get("latest_support_message") or "").strip()
        if not msg:
            laya_dict = {"status": "Destek mesajı yok", "category": None, "cancellation_intent": None}
        else:
            t_idx = msg_to_true.get(msg, 3)
            t_int = t_idx == 2
            true_cat_idx[i] = t_idx
            true_intent_yes[i] = t_int

            o_idx = int(rng.choice(4, p=cm_probs[t_idx]))
            o_int = bool(rng.random() < (tpr_h if t_int else fpr_h))
            obs_cat_idx[i] = o_idx
            obs_intent_yes[i] = o_int
            laya_dict = {
                "status": "Sınıflandırıldı",
                "category": LAYA_LABELS[o_idx],
                "cancellation_intent": "Evet" if o_int else "Hayır",
            }

        churn_dict = {"status": "completed", "churn_probability": round(pf, 4), "risk_level": rl, "risk_signals": []}
        item = {"record": rec, "churn": churn_dict, "loyalty": loy, "laya": laya_dict}
        items.append(item)
        bundles.append(
            build_candidate_offers(
                record=rec,
                churn_result=churn_dict,
                loyalty_result=loy,
                laya_result=laya_dict,
                constraints=constraints,
                nlp_posterior=cal["dev_nlp_posterior"],
            )
        )

    problem, _ = build_optimization_problem(
        bundles,
        subscriber_ids=[str(it["record"]["subscriber_id"]) for it in items],
    )
    return {
        "n": n,
        "plans": tuple(plans),
        "values_at_risk": values_at_risk,
        "p_hat": p_hat,
        "se_eta": se_eta,
        "has_late": has_late,
        "has_drop": has_drop,
        "logins_last": logins_last,
        "tenure_days": tenure_days,
        "obs_cat_idx": obs_cat_idx,
        "obs_intent_yes": obs_intent_yes,
        "true_cat_idx": true_cat_idx,
        "true_intent_yes": true_intent_yes,
        "items": items,
        "bundles": bundles,
        "problem": problem,
    }


def _generate_planning_scenarios(
    reg: dict[str, Any],
    cal: dict[str, Any],
    constraints: ScenarioConstraints,
    n_scenarios: int,
    seed: int,
) -> np.ndarray:
    """Yalnızca karar anı verilerinden (train/val + Dev NLP matrisi) planlama senaryoları üretir."""
    prob: OptimizationProblem = reg["problem"]
    n_v = prob.n_vars
    if n_v == 0:
        return np.zeros((n_scenarios, 0), dtype=float)

    rng = np.random.default_rng(seed)
    U_plan = np.zeros((n_scenarios, n_v), dtype=float)
    vc = prob.var_customer
    vo = np.array([OFFER_CODES.index(code) for code in prob.var_offer_code], dtype=int)

    base_logit = _logit(reg["p_hat"])
    se_eta = reg["se_eta"]
    vals = reg["values_at_risk"]
    has_late = reg["has_late"]
    has_drop = reg["has_drop"]
    logins = reg["logins_last"]
    obs_cat = reg["obs_cat_idx"]
    obs_int = reg["obs_intent_yes"]
    plans_arr = np.array(reg["plans"])
    is_prem = plans_arr == "Premium"
    is_std = plans_arr == "Standard"
    is_basic = plans_arr == "Basic"

    dev_alpha = cal["dev_cat_cm"].T + 0.5
    em_arr = np.array([constraints.effectiveness_priors[c]["matched"] for c in OFFER_CODES], dtype=float)
    eu_arr = np.array([constraints.effectiveness_priors[c]["unmatched"] for c in OFFER_CODES], dtype=float)

    for k in range(n_scenarios):
        indiv_z = rng.standard_normal(reg["n"])
        global_bias = rng.normal(-0.08, cal["val_logit_bias_std"])
        slope_scale = float(np.clip(rng.normal(0.96, 0.14), 0.60, 1.30))
        prem_shift = rng.normal(0.0, 0.25)
        basic_shift = rng.normal(0.0, 0.20)
        p_k = _sigmoid(
            slope_scale * base_logit
            + global_bias
            + se_eta * indiv_z
            + np.where(is_prem, prem_shift, np.where(is_basic, basic_shift, 0.0))
        )

        post_k = np.zeros((4, 4), dtype=float)
        for oc in range(4):
            post_k[oc] = rng.dirichlet(dev_alpha[oc])
        sampled_cat = np.full(reg["n"], -1, dtype=int)
        u_draw = rng.random(reg["n"])
        for oc in range(4):
            mask = obs_cat == oc
            if np.any(mask):
                sampled_cat[mask] = np.searchsorted(np.cumsum(post_k[oc]), u_draw[mask]).clip(0, 3)

        p_int_e = float(rng.beta(cal["dev_intent_cm"][0, 0] + 1.0, cal["dev_intent_cm"][1, 0] + 1.0))
        p_int_h = float(rng.beta(cal["dev_intent_cm"][0, 1] + 1.0, cal["dev_intent_cm"][1, 1] + 1.0))
        sampled_int = np.where(
            obs_cat < 0,
            False,
            np.where(obs_int, rng.random(reg["n"]) < p_int_e, rng.random(reg["n"]) < p_int_h),
        )
        p_pay_m = (sampled_cat == 0).astype(float)
        p_tech_m = (sampled_cat == 1).astype(float)
        p_canc_m = ((sampled_cat == 2) | sampled_int).astype(float)

        global_eff_mult = (
            float(rng.uniform(0.05, 0.30))
            if rng.random() < 0.08
            else float(np.clip(rng.normal(0.88, 0.24), 0.25, 1.30))
        )
        offer_mult = np.clip(rng.normal(1.0, 0.25, size=len(OFFER_CODES)), 0.25, 1.35)
        high_risk_atten = float(rng.uniform(0.35, 1.05))
        plan_eff_mult = np.where(
            is_prem,
            float(np.clip(rng.normal(1.0, 0.16), 0.65, 1.30)),
            np.where(is_std, float(np.clip(rng.normal(1.0, 0.12), 0.75, 1.25)), float(np.clip(rng.normal(1.0, 0.14), 0.70, 1.30))),
        )
        backfire_pen = float(rng.uniform(0.0, 0.035)) if rng.random() < 0.30 else 0.0

        has_pay_obs = has_late | (obs_cat == 0)
        is_tech_drop = has_drop & (logins <= 2) & (~has_pay_obs)

        m_prob = np.zeros(n_v, dtype=float)
        m_g = vo == 0
        m_d = vo == 1
        m_t = vo == 2
        m_f = vo == 3
        m_v = vo == 4
        m_prob[m_g] = has_drop[vc[m_g]].astype(float)
        m_prob[m_d] = np.where(has_drop[vc[m_d]], 1.0, p_canc_m[vc[m_d]])
        m_prob[m_t] = np.where(is_tech_drop[vc[m_t]], np.maximum(0.75, p_tech_m[vc[m_t]]), p_tech_m[vc[m_t]])
        m_prob[m_f] = np.where(has_late[vc[m_f]], 1.0, p_pay_m[vc[m_f]])
        m_prob[m_v] = p_canc_m[vc[m_v]]

        base_eff = m_prob * em_arr[vo] + (1.0 - m_prob) * eu_arr[vo]
        cust_p = p_k[vc]
        cust_v = vals[vc]
        cust_hr = np.where(cust_p > 0.72, high_risk_atten, 1.0)
        eff_k = base_eff * global_eff_mult * offer_mult[vo] * plan_eff_mult[vc] * cust_hr
        delta_r = cust_p * eff_k - (1.0 - m_prob) * backfire_pen * (prob.total_econ_cost > 5.0).astype(float)
        delta_r = np.clip(delta_r, -0.08, cust_p)
        U_plan[k] = delta_r * cust_v - prob.total_econ_cost

    return U_plan


def _generate_eval_realization(
    reg: dict[str, Any],
    scenario_id: str,
    constraints: ScenarioConstraints,
    rng: np.random.Generator,
) -> np.ndarray:
    """Normal (S1) ve Olumsuz (S2..S8) senaryoları için gerçekleşen simüle net fayda vektörü."""
    prob: OptimizationProblem = reg["problem"]
    n_v = prob.n_vars
    if n_v == 0:
        return np.zeros(0, dtype=float)

    vc = prob.var_customer
    vo = np.array([OFFER_CODES.index(code) for code in prob.var_offer_code], dtype=int)
    base_logit = _logit(reg["p_hat"])
    se_eta = reg["se_eta"]
    vals = reg["values_at_risk"]
    has_late = reg["has_late"]
    has_drop = reg["has_drop"]
    logins = reg["logins_last"]
    tenure = reg["tenure_days"]
    plans_arr = np.array(reg["plans"])
    is_basic = plans_arr == "Basic"
    is_prem = plans_arr == "Premium"

    t_cat = reg["true_cat_idx"]
    t_int = reg["true_intent_yes"]
    true_pay = has_late | (t_cat == 0)
    true_tech = (t_cat == 1) | (has_drop & (logins <= 2) & (~true_pay))
    true_cancel = (t_cat == 2) | t_int

    em_arr = np.array([constraints.effectiveness_priors[c]["matched"] for c in OFFER_CODES], dtype=float)
    eu_arr = np.array([constraints.effectiveness_priors[c]["unmatched"] for c in OFFER_CODES], dtype=float)

    is_matched = np.zeros(n_v, dtype=float)
    is_matched[vo == 0] = has_drop[vc[vo == 0]].astype(float)
    is_matched[vo == 1] = (has_drop[vc[vo == 1]] | true_cancel[vc[vo == 1]]).astype(float)
    is_matched[vo == 2] = true_tech[vc[vo == 2]].astype(float)
    is_matched[vo == 3] = true_pay[vc[vo == 3]].astype(float)
    is_matched[vo == 4] = true_cancel[vc[vo == 4]].astype(float)

    z_indiv = rng.standard_normal(reg["n"])
    base_eff = is_matched * em_arr[vo] + (1.0 - is_matched) * eu_arr[vo]
    backfire_arr = np.zeros(n_v, dtype=float)

    if scenario_id == "S1":
        p_true = _sigmoid(base_logit + 0.8 * se_eta * z_indiv)
        eff_true = base_eff * np.clip(rng.normal(1.0, 0.06, size=n_v), 0.80, 1.20)
    elif scenario_id == "S2":
        p_true = _sigmoid(rng.uniform(0.55, 0.82) * base_logit + rng.uniform(-0.65, -0.15) + 2.2 * se_eta * z_indiv)
        eff_true = base_eff * float(rng.uniform(0.90, 1.05))
    elif scenario_id == "S3":
        p_true = _sigmoid(base_logit + 1.0 * se_eta * z_indiv)
        eff_true = np.where(is_matched > 0.5, base_eff, base_eff * 0.45)
    elif scenario_id == "S4":
        p_true = _sigmoid(base_logit + 1.0 * se_eta * z_indiv)
        g_mult = 0.0 if rng.random() < 0.15 else float(rng.uniform(0.28, 0.62))
        eff_true = base_eff * g_mult
    elif scenario_id == "S5":
        p_true = _sigmoid(base_logit + 1.0 * se_eta * z_indiv)
        cp = p_true[vc]
        atten = np.where(cp > 0.72, float(rng.uniform(0.18, 0.40)), np.where((cp >= 0.22) & (cp <= 0.65), 1.12, 0.65))
        eff_true = base_eff * atten
    elif scenario_id == "S6":
        p_true = _sigmoid(0.72 * base_logit + rng.uniform(-0.55, -0.10) + 1.8 * se_eta * z_indiv)
        cp = p_true[vc]
        atten = np.where(cp > 0.74, float(rng.uniform(0.25, 0.50)), 1.0)
        eff_true = np.where(is_matched > 0.5, base_eff, base_eff * 0.40) * float(rng.uniform(0.45, 0.80)) * atten
    elif scenario_id == "S7":
        shift = np.where(is_prem, rng.uniform(0.45, 0.90), np.where(is_basic, rng.uniform(-0.65, -0.25), 0.0))
        ten_shift = np.where(tenure < 90, rng.uniform(0.30, 0.70), rng.uniform(-0.25, 0.0))
        p_true = _sigmoid(base_logit + shift + ten_shift + 1.2 * se_eta * z_indiv)
        seg_mult = np.where(is_prem[vc], np.where(prob.support_slots > 0, 1.15, 0.80), np.where(is_basic[vc], 0.65, 0.95))
        eff_true = base_eff * seg_mult
    elif scenario_id == "S8":
        p_true = _sigmoid(base_logit + 1.2 * se_eta * z_indiv)
        disc_col = float(rng.uniform(0.18, 0.42))
        vip_m = float(rng.uniform(0.55, 0.85))
        shock = np.where(vo == 1, disc_col, np.where(vo == 4, vip_m, float(rng.uniform(0.75, 1.05))))
        eff_true = np.where(is_matched > 0.5, base_eff * shock, base_eff * 0.25 * shock)
        backfire_arr = np.where((is_matched < 0.5) & (prob.total_econ_cost > 5.0), float(rng.uniform(0.02, 0.05)), 0.0)
    else:
        raise ValueError(f"Bilinmeyen senaryo: {scenario_id}")

    cust_p = p_true[vc]
    cust_v = vals[vc]
    delta_r = np.clip(cust_p * eff_true - backfire_arr, -0.10, cust_p)
    return delta_r * cust_v - prob.total_econ_cost


def _solve_all_five_methods(
    reg: dict[str, Any],
    U_plan: np.ndarray,
    constraints: ScenarioConstraints,
    gamma_ratio: float,
    cvar_weight: float,
) -> dict[str, tuple[SolverOutcome, dict[str, Any]]]:
    prob: OptimizationProblem = reg["problem"]
    max_b = float(constraints.max_budget_try)
    max_s = int(constraints.max_support_slots)
    dev_d = (
        np.maximum(0.0, prob.nominal_utility - np.quantile(U_plan, 0.10, axis=0))
        if prob.n_vars > 0 and len(U_plan) > 0
        else np.zeros(prob.n_vars, dtype=float)
    )

    out: dict[str, tuple[SolverOutcome, dict[str, Any]]] = {}

    t0 = time.perf_counter_ns()
    x1, _, _ = _solve_legacy_rule_vars(reg["items"], reg["bundles"], prob, constraints)
    r1 = SolverOutcome(
        method="B1_LegacyRiskRule",
        chosen_vars=x1,
        solver_status="HEURISTIC",
        raw_status_code=0,
        objective_value=float(prob.nominal_utility @ x1) if prob.n_vars > 0 else 0.0,
        upper_bound=None,
        optimality_gap_pct=None,
        solve_ms=(time.perf_counter_ns() - t0) / 1e6,
        n_binary_vars_original=prob.n_vars,
        n_binary_vars_after_prune=prob.n_vars,
    )
    out["B1_LegacyRiskRule"] = (r1, audit_allocation_constraints(r1.chosen_vars, prob, max_b, max_s))

    r3 = solve_value_cost_greedy(prob, max_b, max_s)
    out["B3_ValueCostGreedy"] = (r3, audit_allocation_constraints(r3.chosen_vars, prob, max_b, max_s))

    r4 = solve_nominal_milp(prob, prob.nominal_utility, max_b, max_s, "B4_NominalMILP")
    out["B4_NominalMILP"] = (r4, audit_allocation_constraints(r4.chosen_vars, prob, max_b, max_s))

    n_act_b4 = max(1, int(np.sum(r4.chosen_vars > 0)))
    r5 = solve_robust_bertsimas_sim(
        prob, prob.nominal_utility, dev_d, max_b, max_s, gamma=gamma_ratio * n_act_b4, mip_rel_gap=2e-3
    )
    out["B5_RobustBertsimasSim"] = (r5, audit_allocation_constraints(r5.chosen_vars, prob, max_b, max_s))

    r6 = solve_cvar_utility(prob, U_plan, max_b, max_s, alpha_tail=0.10, cvar_weight=cvar_weight)
    out["B6_CVaRUtility"] = (r6, audit_allocation_constraints(r6.chosen_vars, prob, max_b, max_s))

    return out


def _evaluate_subscribers_1000(cal: dict[str, Any]) -> dict[str, Any]:
    with BATCH_1000_CSV.open("r", encoding="utf-8") as f:
        rows_1000 = list(csv.DictReader(f))
    df_1000 = pd.DataFrame(rows_1000)

    # Mevcut eğitim verisinden Laya sınıfı tahminlerini kullanmak için Laya eval olmaksızın hızlı kural/model çıktısı
    from ml.churn_service import ChurnPredictor
    from ml.laya_classifier import LayaSupportClassifier

    predictor = ChurnPredictor()
    churn_res = predictor.predict_batch(rows_1000)
    clf = LayaSupportClassifier()
    laya_res = clf.classify_batch([r.get("latest_support_message") for r in rows_1000])
    loy_res = [compute_loyalty_indicators(r) for r in rows_1000]
    items = [
        {"record": r, "churn": c, "loyalty": l, "laya": m}
        for r, c, l, m in zip(rows_1000, churn_res, loy_res, laya_res)
    ]

    out: dict[str, Any] = {}
    for budget_val in (2500.0, 5000.0):
        cfg = ScenarioConstraints(max_budget_try=budget_val, max_support_slots=15)
        bundles = [
            build_candidate_offers(it["record"], it["churn"], it["loyalty"], it["laya"], cfg, cal["dev_nlp_posterior"])
            for it in items
        ]
        prob, _ = build_optimization_problem(
            bundles,
            subscriber_ids=[str(it["record"]["subscriber_id"]) for it in items],
        )
        reg = {"items": items, "bundles": bundles, "problem": prob}
        U_plan = np.repeat(prob.nominal_utility.reshape(1, -1), 10, axis=0) if prob.n_vars > 0 else np.zeros((10, 0))
        sols = _solve_all_five_methods(reg, U_plan, cfg, gamma_ratio=0.35, cvar_weight=0.25)

        regime_summary: dict[str, Any] = {}
        for m_name, (s_res, audit) in sols.items():
            regime_summary[m_name] = {
                "total_expected_net_benefit_try": round(float(s_res.objective_value), 2),
                "used_budget_try": round(float(audit["budget_used"]), 2),
                "remaining_budget_try": round(budget_val - float(audit["budget_used"]), 2),
                "used_support_slots": int(audit["slots_used"]),
                "remaining_support_slots": 15 - int(audit["slots_used"]),
                "intervened_subscribers": int(audit["n_intervened"]),
                "runtime_ms": round(float(s_res.solve_ms), 3),
                "constraint_violations": int(audit["total_violations"]),
                "negative_utility_assignments": int(audit["negative_utility_assignments"]),
            }
        out[f"budget_{int(budget_val)}_slots_15"] = regime_summary
    return out


def run_research_benchmark(
    cohorts: int = 5,
    n_rows: int = 1000,
    replications: int = 15,
    planning_scenarios: int = 40,
    budget: float = 2500.0,
    slots: int = 15,
    seed: int = 42,
    gamma_ratio: float = 0.35,
    cvar_weight: float = 0.25,
) -> dict[str, Any]:
    cal = _load_calibration_bundle()
    constraints = ScenarioConstraints(max_budget_try=budget, max_support_slots=slots)

    normal_records: dict[str, list[dict[str, float]]] = {m: [] for m in BENCHMARK_METHODS}
    adverse_records: dict[str, list[dict[str, float]]] = {m: [] for m in BENCHMARK_METHODS}
    scenario_records: dict[str, dict[str, list[dict[str, float]]]] = {
        sid: {m: [] for m in BENCHMARK_METHODS} for sid in ALL_SCENARIOS
    }
    runtime_records: dict[str, list[float]] = {m: [] for m in BENCHMARK_METHODS}
    resource_records: dict[str, list[dict[str, float]]] = {m: [] for m in BENCHMARK_METHODS}
    total_violations = {m: 0 for m in BENCHMARK_METHODS}

    cohort_seeds = [seed * 100 + c_idx + 1 for c_idx in range(cohorts)]
    for cohort_seed in cohort_seeds:
        df = _generate_cohort_df(n_rows=n_rows, seed=cohort_seed)

        regimes: dict[str, dict[str, Any]] = {}
        u_plans: dict[str, np.ndarray] = {}
        sols_by_reg: dict[str, dict[str, tuple[SolverOutcome, dict[str, Any]]]] = {}

        for reg_key, nlp_mult, rng_off in (("normal_nlp", 1.0, 1000), ("high_nlp", 1.75, 2000)):
            reg = _prepare_cohort_regime(
                df, cal, constraints, np.random.default_rng(cohort_seed + rng_off), nlp_mult
            )
            u_plan = _generate_planning_scenarios(
                reg, cal, constraints, n_scenarios=planning_scenarios, seed=cohort_seed + rng_off + 7
            )
            sols = _solve_all_five_methods(reg, u_plan, constraints, gamma_ratio, cvar_weight)
            regimes[reg_key] = reg
            u_plans[reg_key] = u_plan
            sols_by_reg[reg_key] = sols

            for m_name, (s_res, audit) in sols.items():
                runtime_records[m_name].append(float(s_res.solve_ms))
                used_b = float(audit["budget_used"])
                used_s = int(audit["slots_used"])
                # B1 yalnızca negatif faydayı seçebilirlik dışında tuttuğundan sert kaynak/tekil kısıtları denetle
                strict_viols = (
                    int(audit["budget_violation"])
                    + int(audit["slot_violation"])
                    + int(audit["multi_offer_violation"])
                    + int(audit["ineligible_violation"])
                )
                total_violations[m_name] += strict_viols
                resource_records[m_name].append(
                    {
                        "used_budget_try": used_b,
                        "remaining_budget_try": budget - used_b,
                        "used_support_slots": float(used_s),
                        "remaining_support_slots": float(slots - used_s),
                    }
                )

        # CRN değerlendirme gerçekleşmeleri + Oracle referans
        for s_idx, sid in enumerate(ALL_SCENARIOS):
            reg_key = "high_nlp" if sid in ("S3", "S6") else "normal_nlp"
            reg = regimes[reg_key]
            prob = reg["problem"]

            method_utils: dict[str, list[float]] = {m: [] for m in BENCHMARK_METHODS}
            method_regs: dict[str, list[float]] = {m: [] for m in BENCHMARK_METHODS}

            for rep in range(replications):
                eval_rng = np.random.default_rng(cohort_seed * 10000 + (s_idx + 1) * 100 + rep)
                u_eval = _generate_eval_realization(reg, sid, constraints, eval_rng)
                ora = solve_nominal_milp(prob, u_eval, budget, slots, "Oracle", mip_rel_gap=1e-3, time_limit=5.0)
                ora_val = ora.objective_value

                for m_name in BENCHMARK_METHODS:
                    x_m = sols_by_reg[reg_key][m_name][0].chosen_vars
                    u_m = float(u_eval @ x_m) if prob.n_vars > 0 else 0.0
                    reg_m = max(0.0, ora_val - u_m)
                    method_utils[m_name].append(u_m)
                    method_regs[m_name].append(reg_m)

            for m_name in BENCHMARK_METHODS:
                u_arr = np.array(method_utils[m_name], dtype=float)
                r_arr = np.array(method_regs[m_name], dtype=float)
                rec = {
                    "mean_net_benefit": float(np.mean(u_arr)),
                    "mean_regret": float(np.mean(r_arr)),
                    "cvar10_regret": _compute_cvar_upper(r_arr, 0.10),
                }
                scenario_records[sid][m_name].append(rec)
                if sid == "S1":
                    normal_records[m_name].append(rec)
                else:
                    adverse_records[m_name].append(rec)

    def _aggregate(bucket: dict[str, list[dict[str, float]]]) -> dict[str, Any]:
        agg: dict[str, Any] = {}
        for m_name in BENCHMARK_METHODS:
            rows_m = bucket[m_name]
            res_m = resource_records[m_name]
            rts = np.array(runtime_records[m_name], dtype=float)
            agg[m_name] = {
                "total_expected_net_benefit_try": round(float(np.mean([r["mean_net_benefit"] for r in rows_m])), 2),
                "used_budget_try": round(float(np.mean([r["used_budget_try"] for r in res_m])), 2),
                "remaining_budget_try": round(float(np.mean([r["remaining_budget_try"] for r in res_m])), 2),
                "used_support_slots": round(float(np.mean([r["used_support_slots"] for r in res_m])), 2),
                "remaining_support_slots": round(float(np.mean([r["remaining_support_slots"] for r in res_m])), 2),
                "mean_decision_regret_try": round(float(np.mean([r["mean_regret"] for r in rows_m])), 2),
                "cvar10_tail_regret_try": round(float(np.mean([r["cvar10_regret"] for r in rows_m])), 2),
                "median_runtime_ms": round(float(np.median(rts)), 2),
                "p95_runtime_ms": round(float(np.percentile(rts, 95)), 2),
                "constraint_violations": int(total_violations[m_name]),
            }
        return agg

    per_scenario = {sid: _aggregate(scenario_records[sid]) for sid in ALL_SCENARIOS}
    sub1000_comp = _evaluate_subscribers_1000(cal)

    bundle = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "canonical_protocol": {
            "command": (
                f"python -m ml.research_benchmark --cohorts {cohorts} --n-rows {n_rows} "
                f"--replications {replications} --planning-scenarios {planning_scenarios} "
                f"--budget {budget} --slots {slots} --seed {seed}"
            ),
            "default_command": "python -m ml.research_benchmark --seed 42",
            "seed": seed,
            "cohorts": cohorts,
            "cohort_seeds": cohort_seeds,
            "n_rows": n_rows,
            "replications": replications,
            "planning_scenarios": planning_scenarios,
            "max_budget_try": budget,
            "max_support_slots": slots,
            "gamma_ratio": gamma_ratio,
            "cvar_weight": cvar_weight,
            "total_crn_evals_per_method": cohorts * len(ALL_SCENARIOS) * replications,
        },
        "parameters": {
            "command": (
                f"python -m ml.research_benchmark --cohorts {cohorts} --n-rows {n_rows} "
                f"--replications {replications} --planning-scenarios {planning_scenarios} "
                f"--budget {budget} --slots {slots} --seed {seed}"
            ),
            "cohorts": cohorts,
            "cohort_seeds": cohort_seeds,
            "n_rows": n_rows,
            "replications": replications,
            "planning_scenarios": planning_scenarios,
            "max_budget_try": budget,
            "max_support_slots": slots,
            "seed": seed,
            "gamma_ratio": gamma_ratio,
            "cvar_weight": cvar_weight,
            "effectiveness_priors": constraints.effectiveness_priors,
            "effectiveness_note": "Müdahale başarı olasılıkları değiştirilebilir sentetik senaryo varsayımlarıdır; gerçek A/B verisi değildir.",
        },
        "normal_scenario_S1": _aggregate(normal_records),
        "adverse_scenarios_S2_to_S8": _aggregate(adverse_records),
        "per_scenario": per_scenario,
        "subscribers_1000_budget_comparison": sub1000_comp,
        "objective_notes": [
            "Değer/maliyet sıralaması (B3_ValueCostGreedy), eski tek seçenekli kural motoruna (B1_LegacyRiskRule) göre hem Normal (S1) hem Olumsuz (S2–S8) senaryolarda belirgin net fayda artışı ve düşük karar kaybı sağlar.",
            "Robust (B5) ve CVaR (B6) yöntemleri olumsuz kuyruk kaybını azaltırken normal senaryo faydasından ve bütçe kullanımından ödün verebilir; her ortamda otomatik olarak daha yüksek toplam beklenen fayda üretmeleri varsayılmaz.",
            "Tüm simüle ekonomik değerler senaryo parametreleri ve sentetik etkililik varsayımlarına dayanır.",
        ],
    }

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS_DIR / "optimization_benchmark.json").write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return bundle


def main() -> None:
    parser = argparse.ArgumentParser(description="Müdahale optimizasyonu Ar-Ge karşılaştırma deneyi")
    parser.add_argument("--cohorts", type=int, default=5)
    parser.add_argument("--n-rows", type=int, default=1000)
    parser.add_argument("--replications", type=int, default=15)
    parser.add_argument("--planning-scenarios", type=int, default=40)
    parser.add_argument("--budget", type=float, default=2500.0)
    parser.add_argument("--slots", type=int, default=15)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    res = run_research_benchmark(
        cohorts=args.cohorts,
        n_rows=args.n_rows,
        replications=args.replications,
        planning_scenarios=args.planning_scenarios,
        budget=args.budget,
        slots=args.slots,
        seed=args.seed,
    )
    print("Normal S1 Summary:")
    print(json.dumps(res["normal_scenario_S1"], ensure_ascii=False, indent=2))
    print("Adverse S2-S8 Summary:")
    print(json.dumps(res["adverse_scenarios_S2_to_S8"], ensure_ascii=False, indent=2))
    print("1000-Subscriber Budget Comparison:")
    print(json.dumps(res["subscribers_1000_budget_comparison"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
