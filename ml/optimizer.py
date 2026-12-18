"""Çok seçenekli müdahale optimizasyonu ve kaynak kısıtı çözücüleri.

İçerdiği yöntemler:
- `value_cost_greedy`: İlk ürün sürümü için varsayılan çift kaynaklı değer/maliyet sıralaması (B3)
- `legacy_risk_rule`: Eski tek seçenekli risk öncelikli kural motoru referansı (B1)
- `risk_priority_multi_offer`: Çok seçenekli risk öncelikli açgözlü sıralama (B2)
- `nominal_milp`: HiGHS kesin tamsayılı doğrusal optimizasyon (B4)
- `solve_robust_bertsimas_sim`: Kesin Bertsimas-Sim dayanıklı optimizasyon (B5 / Ar-Ge)
- `solve_cvar_utility`: Rockafellar-Uryasev CVaR stokastik MILP optimizasyonu (B6 / Ar-Ge)
"""

from __future__ import annotations

import heapq
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
from scipy import sparse
from scipy.optimize import Bounds, LinearConstraint, linprog, milp

from ml.interventions import (
    NO_INTERVENTION_MESSAGE,
    CandidateOffer,
    ScenarioConstraints,
    _select_candidate_offer,
    build_candidate_offers,
    load_dev_nlp_posterior,
)

SUPPORTED_SELECTION_METHODS: tuple[str, ...] = (
    "value_cost_greedy",
    "legacy_risk_rule",
    "risk_priority_multi_offer",
    "nominal_milp",
)


@dataclass(frozen=True)
class OptimizationProblem:
    """Tüm çözücülerin paylaştığı kompakt ikili karar problemi temsili."""

    n_customers: int
    n_vars: int
    var_customer: np.ndarray
    var_offer_code: tuple[str, ...]
    budget_cost: np.ndarray
    support_slots: np.ndarray
    total_econ_cost: np.ndarray
    nominal_utility: np.ndarray
    customer_vars: tuple[tuple[int, ...], ...]
    subscriber_ids: tuple[str, ...] | None = None


def _entity_groups(
    problem: OptimizationProblem,
) -> tuple[np.ndarray, list[list[int]], list[str]]:
    """Her satırı benzersiz `subscriber_id` varlığına eşler (abone başına en fazla 1 müdahale)."""
    key_to_ent: dict[str, int] = {}
    ent_keys: list[str] = []
    ent_vars: list[list[int]] = []
    row_to_ent = np.zeros(problem.n_customers, dtype=int)

    for r in range(problem.n_customers):
        raw_sid = (
            problem.subscriber_ids[r]
            if problem.subscriber_ids is not None and r < len(problem.subscriber_ids)
            else ""
        )
        sid = str(raw_sid or "").strip() or f"__row_{r}"
        if sid not in key_to_ent:
            key_to_ent[sid] = len(ent_keys)
            ent_keys.append(sid)
            ent_vars.append([])
        eid = key_to_ent[sid]
        row_to_ent[r] = eid
        ent_vars[eid].extend(problem.customer_vars[r])

    return row_to_ent, ent_vars, ent_keys


@dataclass(frozen=True)
class SolverOutcome:
    method: str
    chosen_vars: np.ndarray
    solver_status: str
    raw_status_code: int
    objective_value: float
    upper_bound: float | None
    optimality_gap_pct: float | None
    solve_ms: float
    n_binary_vars_original: int
    n_binary_vars_after_prune: int
    note: str = ""


def _status_label(res: Any) -> str:
    if res is None:
        return "ERROR"
    if res.status == 0 and res.x is not None:
        return "OPTIMAL"
    if res.status == 1 and res.x is not None:
        return "TIME_LIMIT_FEASIBLE"
    if res.status == 2:
        return "INFEASIBLE"
    return f"OTHER_{res.status}"


def build_optimization_problem(
    bundles: list[dict[str, Any]],
    subscriber_ids: tuple[str, ...] | list[str] | None = None,
) -> tuple[OptimizationProblem, dict[int, CandidateOffer]]:
    """Aday teklif demetlerinden sayısal optimizasyon problemi ve değişken-teklif eşlemesi kurar."""
    var_cust: list[int] = []
    var_code: list[str] = []
    b_costs: list[float] = []
    s_slots: list[int] = []
    tot_costs: list[float] = []
    nom_u: list[float] = []
    cust_vars: list[list[int]] = [[] for _ in range(len(bundles))]
    var_to_offer: dict[int, CandidateOffer] = {}

    for i, bundle in enumerate(bundles):
        for cand in bundle["candidates"]:
            v_idx = len(var_cust)
            var_cust.append(i)
            var_code.append(cand.offer_code)
            b_costs.append(float(cand.estimated_cost_try))
            s_slots.append(int(cand.support_slots_required))
            tot_costs.append(float(cand.total_economic_cost_try))
            nom_u.append(float(cand.expected_net_benefit_try))
            cust_vars[i].append(v_idx)
            var_to_offer[v_idx] = cand

    if subscriber_ids is not None:
        norm_sids: tuple[str, ...] | None = tuple(str(s) for s in subscriber_ids)
    elif any(str(b.get("subscriber_id") or "").strip() for b in bundles):
        norm_sids = tuple(
            str(b.get("subscriber_id") or "").strip() or f"__row_{i}"
            for i, b in enumerate(bundles)
        )
    else:
        norm_sids = None
    problem = OptimizationProblem(
        n_customers=len(bundles),
        n_vars=len(var_cust),
        var_customer=np.array(var_cust, dtype=int),
        var_offer_code=tuple(var_code),
        budget_cost=np.array(b_costs, dtype=float),
        support_slots=np.array(s_slots, dtype=int),
        total_econ_cost=np.array(tot_costs, dtype=float),
        nominal_utility=np.array(nom_u, dtype=float),
        customer_vars=tuple(tuple(vs) for vs in cust_vars),
        subscriber_ids=norm_sids,
    )
    return problem, var_to_offer


def audit_allocation_constraints(
    chosen_vars: np.ndarray,
    problem: OptimizationProblem,
    max_budget: float,
    max_slots: int,
    utility_vec: np.ndarray | None = None,
) -> dict[str, Any]:
    """Bir karar vektörünün bütçe, slot, benzersiz abone tek-teklif, geçerlilik ve negatif fayda kurallarını denetler."""
    x = np.asarray(chosen_vars, dtype=int)
    if problem.n_vars == 0:
        return {
            "budget_used": 0.0,
            "slots_used": 0,
            "budget_violation": 0,
            "slot_violation": 0,
            "multi_offer_violation": 0,
            "duplicate_subscriber_violation": 0,
            "ineligible_violation": 0,
            "negative_utility_assignments": 0,
            "total_violations": 0,
            "n_intervened": 0,
        }

    used_b = float(problem.budget_cost @ x)
    used_s = int(problem.support_slots @ x)
    per_cust = np.bincount(problem.var_customer, weights=x, minlength=problem.n_customers)
    row_multi_viol = int(np.sum(per_cust > 1))

    row_to_ent, _, ent_keys = _entity_groups(problem)
    var_ent = row_to_ent[problem.var_customer]
    per_ent = np.bincount(var_ent, weights=x, minlength=len(ent_keys))
    dup_sub_viol = int(np.sum(per_ent > 1))
    multi_viol = max(row_multi_viol, dup_sub_viol)

    inelig_viol = int(np.sum((x != 0) & (x != 1)))
    u_arr = problem.nominal_utility if utility_vec is None else utility_vec
    neg_assign = int(np.sum((x > 0) & (u_arr <= 1e-9)))
    b_viol = int(used_b > float(max_budget) + 1e-6)
    s_viol = int(used_s > int(max_slots))

    return {
        "budget_used": round(used_b, 4),
        "slots_used": used_s,
        "budget_violation": b_viol,
        "slot_violation": s_viol,
        "multi_offer_violation": multi_viol,
        "duplicate_subscriber_violation": dup_sub_viol,
        "ineligible_violation": inelig_viol,
        "negative_utility_assignments": neg_assign,
        "total_violations": b_viol + s_viol + multi_viol + inelig_viol,
        "n_intervened": int(np.sum(x > 0)),
    }


def _build_base_constraint_matrix(
    problem: OptimizationProblem,
    active_idx: np.ndarray,
    max_budget: float,
    max_slots: int,
) -> tuple[sparse.csc_matrix, np.ndarray]:
    """Aktif değişkenler için [Bütçe; Destek Slotu; Abone Başına En Çok 1 Teklif] matrisini kurar."""
    m = len(active_idx)
    if m == 0:
        return sparse.csc_matrix((0, 0)), np.zeros(0, dtype=float)

    c_sub = problem.budget_cost[active_idx]
    s_sub = problem.support_slots[active_idx].astype(float)
    row_to_ent, _, _ = _entity_groups(problem)
    cust_sub = row_to_ent[problem.var_customer[active_idx]]

    rows: list[int] = []
    cols: list[int] = []
    vals: list[float] = []
    ub: list[float] = []

    nz_c = np.nonzero(c_sub > 0.0)[0]
    rows.extend([0] * len(nz_c))
    cols.extend(nz_c.tolist())
    vals.extend(c_sub[nz_c].tolist())
    ub.append(max(float(max_budget), 0.0))

    nz_s = np.nonzero(s_sub > 0.0)[0]
    rows.extend([1] * len(nz_s))
    cols.extend(nz_s.tolist())
    vals.extend(s_sub[nz_s].tolist())
    ub.append(float(max(int(max_slots), 0)))

    by_cust: dict[int, list[int]] = {}
    for local_col, cust_id in enumerate(cust_sub):
        by_cust.setdefault(int(cust_id), []).append(local_col)

    r_idx = 2
    for local_cols in by_cust.values():
        if len(local_cols) > 1:
            rows.extend([r_idx] * len(local_cols))
            cols.extend(local_cols)
            vals.extend([1.0] * len(local_cols))
            ub.append(1.0)
            r_idx += 1

    matrix = sparse.csc_matrix((vals, (rows, cols)), shape=(r_idx, m))
    return matrix, np.array(ub, dtype=float)


def exact_scenario_safe_prune(
    problem: OptimizationProblem,
    utility_matrix_rows: np.ndarray,
    max_budget: float,
    max_slots: int,
) -> np.ndarray:
    """Tüm senaryo satırlarında baskılanmış veya uygulanamaz değişkenleri sıfır kayıpla eler."""
    n_v = problem.n_vars
    if n_v == 0:
        return np.zeros(0, dtype=int)

    U_all = (
        utility_matrix_rows.reshape(1, -1)
        if utility_matrix_rows.ndim == 1
        else utility_matrix_rows
    )
    feasible = (problem.budget_cost <= max(float(max_budget), 0.0) + 1e-9) & (
        problem.support_slots <= max(int(max_slots), 0)
    )
    has_pos = np.max(U_all, axis=0) > 1e-9
    cand_mask = feasible & has_pos

    kept: list[int] = []
    _, ent_vars, _ = _entity_groups(problem)
    for ent_vs in ent_vars:
        vs = [v for v in ent_vs if cand_mask[v]]
        if len(vs) <= 1:
            kept.extend(vs)
            continue
        surv_i: list[int] = []
        for idx_a, va in enumerate(vs):
            dominated = False
            ca, sa = problem.budget_cost[va], problem.support_slots[va]
            ua = U_all[:, va]
            for idx_b, vb in enumerate(vs):
                if va == vb:
                    continue
                cb, sb = problem.budget_cost[vb], problem.support_slots[vb]
                if cb <= ca + 1e-12 and sb <= sa:
                    ub = U_all[:, vb]
                    if np.all(ub >= ua - 1e-12):
                        strictly_better = (
                            (cb < ca - 1e-12)
                            or (sb < sa)
                            or bool(np.any(ub > ua + 1e-12))
                        )
                        if strictly_better or idx_b < idx_a:
                            dominated = True
                            break
            if not dominated:
                surv_i.append(va)
        kept.extend(surv_i)

    return np.array(kept, dtype=int)


def _exact_zero_resource_split(
    problem: OptimizationProblem,
    U_stack: np.ndarray,
    active: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Tek sağ kalan adayı (bütçe=0, slot=0) ve pozitif faydalıysa kesin sabitler."""
    if len(active) == 0:
        return np.zeros(0, dtype=int), np.zeros(0, dtype=int)
    row_to_ent, _, _ = _entity_groups(problem)
    by_cust: dict[int, list[int]] = {}
    for v in active:
        by_cust.setdefault(int(row_to_ent[problem.var_customer[v]]), []).append(int(v))
    fixed_one: list[int] = []
    remaining: list[int] = []
    for vs in by_cust.values():
        if (
            len(vs) == 1
            and problem.budget_cost[vs[0]] == 0.0
            and problem.support_slots[vs[0]] == 0
            and bool(np.all(U_stack[:, vs[0]] > 1e-9))
        ):
            fixed_one.append(vs[0])
        else:
            remaining.extend(vs)
    return np.array(fixed_one, dtype=int), np.array(remaining, dtype=int)


def _solve_certified_milp(
    c_obj: np.ndarray,
    A_all: sparse.csc_matrix,
    ub_all: np.ndarray,
    lb_vars: np.ndarray,
    ub_vars: np.ndarray,
    n_binary: int,
    var_customers: np.ndarray,
    obj_const: float = 0.0,
    mip_rel_gap: float = 5e-4,
    abs_gap_tol: float = 0.0,
    time_limit: float = 10.0,
) -> tuple[np.ndarray | None, str, int, float | None, float | None]:
    """Kesin Dual-Sertifikalı ve İndirgenmiş-Maliyet Sabitlemeli HiGHS MILP çözücüsü (min c_obj^T y)."""
    t0 = time.perf_counter()
    n_tot = len(c_obj)
    integ = np.zeros(n_tot, dtype=int)
    integ[:n_binary] = 1

    if n_binary <= 120:
        res = milp(
            c=c_obj,
            integrality=integ,
            bounds=Bounds(lb_vars, ub_vars),
            constraints=LinearConstraint(A_all, -np.inf, ub_all),
            options={"mip_rel_gap": mip_rel_gap, "time_limit": time_limit},
        )
        st = _status_label(res)
        if res.x is None:
            return None, st, int(res.status), None, None
        y = res.x.copy()
        y[:n_binary] = np.round(y[:n_binary])
        val = float(c_obj @ y) + obj_const
        if st == "OPTIMAL":
            return y, "OPTIMAL", 0, val, 0.0
        lp_bnds = [
            (None if np.isneginf(l) else float(l), None if np.isposinf(u) else float(u))
            for l, u in zip(lb_vars, ub_vars)
        ]
        rlp = linprog(c=c_obj, A_ub=A_all, b_ub=ub_all, bounds=lp_bnds, method="highs")
        lb_g = float(rlp.fun) + obj_const if rlp.success else None
        gap = round(max(0.0, (val - lb_g) / max(abs(val), 1e-9)) * 100.0, 4) if lb_g is not None else None
        return y, st, int(res.status), lb_g, gap

    lp_bnds = [
        (None if np.isneginf(l) else float(l), None if np.isposinf(u) else float(u))
        for l, u in zip(lb_vars, ub_vars)
    ]
    rlp = linprog(c=c_obj, A_ub=A_all, b_ub=ub_all, bounds=lp_bnds, method="highs")
    if not rlp.success or rlp.x is None:
        res = milp(
            c=c_obj,
            integrality=integ,
            bounds=Bounds(lb_vars, ub_vars),
            constraints=LinearConstraint(A_all, -np.inf, ub_all),
            options={"mip_rel_gap": mip_rel_gap, "time_limit": max(0.5, time_limit - (time.perf_counter() - t0))},
        )
        st = _status_label(res)
        if res.x is None:
            return None, st, int(res.status), None, None
        y = res.x.copy()
        y[:n_binary] = np.round(y[:n_binary])
        return y, st, int(res.status), None, (0.0 if st == "OPTIMAL" else None)

    lb_global = float(rlp.fun) + obj_const
    y_lp = rlp.x
    x_lp = y_lp[:n_binary]

    is_frac = (x_lp > 1e-6) & (x_lp < 1.0 - 1e-6)
    if not np.any(is_frac):
        y_opt = y_lp.copy()
        y_opt[:n_binary] = np.round(x_lp)
        return y_opt, "OPTIMAL", 0, lb_global, 0.0

    rc_lo = np.abs(rlp.lower.marginals[:n_binary]) if rlp.lower is not None else np.zeros(n_binary)
    rc_hi = np.abs(rlp.upper.marginals[:n_binary]) if rlp.upper is not None else np.zeros(n_binary)
    row_duals = np.abs(rlp.ineqlin.marginals) if rlp.ineqlin is not None else np.zeros(A_all.shape[0])

    cust_vars_local: dict[int, list[int]] = {}
    for idx in range(n_binary):
        cust_vars_local.setdefault(int(var_customers[idx]), []).append(idx)

    cust_row_dual: dict[int, float] = {}
    r_cursor = 2
    for ci, idxs in cust_vars_local.items():
        if len(idxs) > 1:
            cust_row_dual[ci] = float(row_duals[r_cursor]) if r_cursor < len(row_duals) else 0.0
            r_cursor += 1
        else:
            cust_row_dual[ci] = 0.0

    true_rc = np.zeros(n_binary, dtype=float)
    for ci, idxs in cust_vars_local.items():
        pi_c = cust_row_dual[ci]
        for idx in idxs:
            if is_frac[idx]:
                true_rc[idx] = 0.0
            elif x_lp[idx] <= 0.5:
                true_rc[idx] = float(rc_lo[idx])
            else:
                alt_min = min((float(rc_lo[w]) for w in idxs if w != idx), default=np.inf)
                true_rc[idx] = max(
                    float(rc_hi[idx]),
                    min(pi_c, alt_min) if len(idxs) > 1 else float(rc_hi[idx]),
                )

    cust_priority: dict[int, float] = {}
    for ci, idxs in cust_vars_local.items():
        if any(is_frac[idx] for idx in idxs):
            cust_priority[ci] = -1.0
        else:
            cust_priority[ci] = min(float(true_rc[idx]) for idx in idxs)

    n_frac_custs = sum(1 for v in cust_priority.values() if v < 0.0)
    sorted_custs = sorted(cust_priority.keys(), key=lambda c: cust_priority[c])
    free_custs = set(sorted_custs[: min(len(sorted_custs), max(n_frac_custs + 24, 42))])
    x_round = np.round(x_lp)
    cont_idx = np.arange(n_binary, n_tot, dtype=int)

    def _solve_sliced_submilp(free_bin_mask: np.ndarray, t_lim: float, r_gap: float) -> tuple[np.ndarray | None, int]:
        free_b = np.nonzero(free_bin_mask)[0]
        fix_b = np.nonzero(~free_bin_mask)[0]
        x_fix = x_round[fix_b]
        ub_adj = ub_all - (A_all[:, fix_b] @ x_fix) if len(fix_b) > 0 else ub_all.copy()
        keep_cols = np.concatenate([free_b, cont_idx])
        A_s = A_all[:, keep_cols].tocsr()
        row_nnz = np.diff(A_s.indptr)
        zero_rows = row_nnz == 0
        if np.any(zero_rows):
            if np.any(ub_adj[zero_rows] < -1e-5):
                return None, 2
            nz_mask = ~zero_rows
            A_s = A_s[nz_mask]
            ub_s_rhs = ub_adj[nz_mask]
        else:
            ub_s_rhs = ub_adj
        c_s = c_obj[keep_cols]
        lb_s = lb_vars[keep_cols]
        ub_s = ub_vars[keep_cols]
        int_s = np.zeros(len(keep_cols), dtype=int)
        int_s[: len(free_b)] = 1
        r_sub = milp(
            c=c_s,
            integrality=int_s,
            bounds=Bounds(lb_s, ub_s),
            constraints=LinearConstraint(A_s, -np.inf, ub_s_rhs),
            options={"mip_rel_gap": r_gap, "time_limit": max(0.15, t_lim)},
        )
        if r_sub.x is None:
            return None, int(r_sub.status)
        y_full = np.zeros(n_tot, dtype=float)
        y_full[fix_b] = x_fix
        y_full[free_b] = np.round(r_sub.x[: len(free_b)])
        if len(cont_idx) > 0:
            y_full[cont_idx] = r_sub.x[len(free_b) :]
        return y_full, int(r_sub.status)

    inc_mask = np.array([int(var_customers[idx]) in free_custs for idx in range(n_binary)], dtype=bool)
    rem_t = max(0.3, time_limit - (time.perf_counter() - t0))
    y_cand, _ = _solve_sliced_submilp(inc_mask, t_lim=min(1.5, rem_t * 0.45), r_gap=max(1e-4, mip_rel_gap * 0.5))

    y_best: np.ndarray | None = None
    best_val = np.inf
    if y_cand is not None:
        best_val = float(c_obj @ y_cand) + obj_const
        y_best = y_cand
        abs_gap = max(0.0, best_val - lb_global)
        rel_gap = abs_gap / max(abs(best_val), 1e-9)
        if rel_gap <= mip_rel_gap + 1e-9 or (abs_gap_tol > 0.0 and abs_gap <= abs_gap_tol):
            return y_best, "OPTIMAL", 0, lb_global, round(rel_gap * 100.0, 5)

    rem_t = max(0.25, time_limit - (time.perf_counter() - t0))
    if y_best is not None:
        abs_gap = max(0.0, best_val - lb_global)
        exact_free_mask = is_frac | (true_rc <= abs_gap + 1e-6)
    else:
        exact_free_mask = np.ones(n_binary, dtype=bool)

    y_f, st_f = _solve_sliced_submilp(exact_free_mask, t_lim=rem_t, r_gap=mip_rel_gap)
    if y_f is not None:
        val_f = float(c_obj @ y_f) + obj_const
        if val_f < best_val:
            best_val = val_f
            y_best = y_f

    if st_f == 0 and y_best is not None:
        rel_gap = max(0.0, best_val - lb_global) / max(abs(best_val), 1e-9)
        return y_best, "OPTIMAL", 0, lb_global, round(rel_gap * 100.0, 5)

    if y_best is not None:
        rel_gap = max(0.0, best_val - lb_global) / max(abs(best_val), 1e-9)
        st = "OPTIMAL" if rel_gap <= mip_rel_gap + 1e-9 else "TIME_LIMIT_FEASIBLE"
        return y_best, st, (0 if st == "OPTIMAL" else 1), lb_global, round(rel_gap * 100.0, 4)

    return None, (f"OTHER_{st_f}" if st_f != 2 else "INFEASIBLE"), st_f, lb_global, None


# ---------------------------------------------------------------------------
# Çekirdek Çözücüler
# ---------------------------------------------------------------------------

def solve_value_cost_greedy(
    problem: OptimizationProblem,
    max_budget: float,
    max_slots: int,
) -> SolverOutcome:
    """Ürün sürümü (B3): Çift kaynaklı (bütçe + destek kapasitesi) marjinal değer/maliyet sıralaması.

    - Sıfır maliyetli ve sıfır slotlu pozitif faydalı teklifler sıfıra bölme olmadan tabana alınır.
    - Yalnızca destek slotu tüketen (bütçe=0) veya yalnızca bütçe tüketen (slot=0) teklifler
      bütçe/slot sınırları `0` olduğunda bile ayrık ağırlıklandırmayla güvenle sıralanır.
    - Destek kapasitesi dolduğunda slotsuz uygun tekliflere, bütçe tükendiğinde bütçesiz uygun
      tekliflere otomatik geçiş yapılır.
    """
    t0 = time.perf_counter_ns()
    n_v = problem.n_vars
    budget_cap = max(float(max_budget), 0.0)
    slot_cap = max(int(max_slots), 0)

    if n_v == 0:
        return SolverOutcome(
            "value_cost_greedy",
            np.zeros(0, dtype=int),
            "HEURISTIC",
            0,
            0.0,
            None,
            None,
            (time.perf_counter_ns() - t0) / 1e6,
            0,
            0,
        )

    row_to_ent, ent_vars, _ = _entity_groups(problem)
    n_entities = len(ent_vars)
    base_v = np.full(n_entities, -1, dtype=int)
    base_u = np.zeros(n_entities, dtype=float)
    for e_idx, evs in enumerate(ent_vars):
        for v in evs:
            if problem.budget_cost[v] == 0.0 and problem.support_slots[v] == 0:
                u = float(problem.nominal_utility[v])
                if u > base_u[e_idx] + 1e-12:
                    base_u[e_idx] = u
                    base_v[e_idx] = v

    best_x = np.zeros(n_v, dtype=int)
    for e_idx in range(n_entities):
        if base_v[e_idx] >= 0:
            best_x[base_v[e_idx]] = 1
    best_obj = float(np.sum(base_u))

    if budget_cap <= 0.0 and slot_cap <= 0:
        return SolverOutcome(
            "value_cost_greedy",
            best_x,
            "HEURISTIC",
            0,
            best_obj,
            None,
            None,
            (time.perf_counter_ns() - t0) / 1e6,
            n_v,
            n_v,
            note="Bütçe ve destek kapasitesi sıfır; yalnızca sıfır kaynaklı pozitif faydalı teklifler uygulandı.",
        )

    weight_ratios: tuple[float, ...] = (
        (0.25, 0.5, 1.0, 2.0, 4.0) if (budget_cap > 0.0 and slot_cap > 0) else (1.0,)
    )

    for slot_weight_ratio in weight_ratios:
        cur_v = base_v.copy()
        cur_u = base_u.copy()
        cur_c = np.zeros(n_entities, dtype=float)
        cur_s = np.zeros(n_entities, dtype=int)
        rem_b = budget_cap
        rem_s = slot_cap

        cand_list: list[tuple[float, float, int, int]] = []
        for v in range(n_v):
            cb = float(problem.budget_cost[v])
            sl = int(problem.support_slots[v])
            if cb == 0.0 and sl == 0:
                continue
            if cb > budget_cap + 1e-9 or sl > slot_cap:
                continue
            e_idx = int(row_to_ent[problem.var_customer[v]])
            inc = float(problem.nominal_utility[v]) - base_u[e_idx]
            if inc <= 1e-12:
                continue

            b_term = (cb / budget_cap) if budget_cap > 0.0 else 0.0
            s_term = slot_weight_ratio * (sl / float(slot_cap)) if slot_cap > 0 else 0.0
            rw = b_term + s_term
            # Bütçe/slot tüketmeyen durum yukarıda ele alındı; rw sıfıra bölünmeye karşı korunur.
            density = inc / max(rw, 1e-12)
            cand_list.append((density, inc, e_idx, v))

        cand_list.sort(key=lambda item: (-item[0], -item[1]))

        for _, _, e_idx, v in cand_list:
            cb = float(problem.budget_cost[v])
            sl = int(problem.support_slots[v])
            u = float(problem.nominal_utility[v])
            if u <= cur_u[e_idx] + 1e-12:
                continue
            need_b = cb - cur_c[e_idx]
            need_s = sl - cur_s[e_idx]
            if need_b <= rem_b + 1e-9 and need_s <= rem_s:
                rem_b = round(rem_b - need_b, 6)
                rem_s -= need_s
                cur_v[e_idx] = v
                cur_u[e_idx] = u
                cur_c[e_idx] = cb
                cur_s[e_idx] = sl

        tot_u = float(np.sum(cur_u))
        if tot_u > best_obj + 1e-9:
            best_obj = tot_u
            best_x = np.zeros(n_v, dtype=int)
            for e_idx in range(n_entities):
                if cur_v[e_idx] >= 0:
                    best_x[cur_v[e_idx]] = 1

    return SolverOutcome(
        method="value_cost_greedy",
        chosen_vars=best_x,
        solver_status="HEURISTIC",
        raw_status_code=0,
        objective_value=best_obj,
        upper_bound=None,
        optimality_gap_pct=None,
        solve_ms=(time.perf_counter_ns() - t0) / 1e6,
        n_binary_vars_original=n_v,
        n_binary_vars_after_prune=n_v,
    )


def solve_risk_priority_multi_offer(
    problem: OptimizationProblem,
    p_hat: np.ndarray,
    plan_prices: np.ndarray,
    max_budget: float,
    max_slots: int,
) -> SolverOutcome:
    """Çok seçenekli risk öncelikli sıralama (B2): azalan risk sırasıyla en faydalı geçerli teklifi seçer."""
    t0 = time.perf_counter_ns()
    x = np.zeros(problem.n_vars, dtype=int)
    rem_b = max(float(max_budget), 0.0)
    rem_s = max(int(max_slots), 0)
    row_to_ent, _, _ = _entity_groups(problem)
    assigned_entities: set[int] = set()
    order = sorted(
        range(problem.n_customers),
        key=lambda i: (-float(p_hat[i]), -float(plan_prices[i])),
    )
    for i in order:
        ent = int(row_to_ent[i])
        if ent in assigned_entities:
            continue
        best_v = -1
        best_u = 1e-9
        for v in problem.customer_vars[i]:
            if problem.budget_cost[v] <= rem_b + 1e-9 and problem.support_slots[v] <= rem_s:
                u = float(problem.nominal_utility[v])
                if u > best_u:
                    best_u = u
                    best_v = v
        if best_v >= 0:
            x[best_v] = 1
            assigned_entities.add(ent)
            rem_b = round(rem_b - float(problem.budget_cost[best_v]), 6)
            rem_s -= int(problem.support_slots[best_v])
    obj = float(problem.nominal_utility @ x) if problem.n_vars > 0 else 0.0
    return SolverOutcome(
        method="risk_priority_multi_offer",
        chosen_vars=x,
        solver_status="HEURISTIC",
        raw_status_code=0,
        objective_value=obj,
        upper_bound=None,
        optimality_gap_pct=None,
        solve_ms=(time.perf_counter_ns() - t0) / 1e6,
        n_binary_vars_original=problem.n_vars,
        n_binary_vars_after_prune=problem.n_vars,
    )


def solve_nominal_milp(
    problem: OptimizationProblem,
    utility_vec: np.ndarray | None = None,
    max_budget: float = 2500.0,
    max_slots: int = 15,
    method_name: str = "nominal_milp",
    mip_rel_gap: float = 5e-4,
    time_limit: float = 10.0,
) -> SolverOutcome:
    """Kesin HiGHS MILP çözücüsü (B4 ve tam bilgi Oracle referansı)."""
    t0 = time.perf_counter_ns()
    n_v = problem.n_vars
    u_vec = problem.nominal_utility if utility_vec is None else utility_vec
    if n_v == 0:
        return SolverOutcome(method_name, np.zeros(0, dtype=int), "OPTIMAL", 0, 0.0, 0.0, 0.0, 0.0, 0, 0)

    active = exact_scenario_safe_prune(problem, u_vec, max_budget, max_slots)
    fixed_one, rem = _exact_zero_resource_split(problem, u_vec.reshape(1, -1), active)
    m = len(rem)

    x_full = np.zeros(n_v, dtype=int)
    if len(fixed_one) > 0:
        x_full[fixed_one] = 1
    fixed_u = float(np.sum(u_vec[fixed_one])) if len(fixed_one) > 0 else 0.0

    if m == 0:
        return SolverOutcome(
            method=method_name,
            chosen_vars=x_full,
            solver_status="OPTIMAL",
            raw_status_code=0,
            objective_value=fixed_u,
            upper_bound=fixed_u,
            optimality_gap_pct=0.0,
            solve_ms=(time.perf_counter_ns() - t0) / 1e6,
            n_binary_vars_original=n_v,
            n_binary_vars_after_prune=0,
        )

    row_to_ent, _, _ = _entity_groups(problem)
    A, ub = _build_base_constraint_matrix(problem, rem, max_budget, max_slots)
    u_sub = u_vec[rem]
    y, status, raw_code, lb_min, gap_pct = _solve_certified_milp(
        c_obj=-u_sub,
        A_all=A,
        ub_all=ub,
        lb_vars=np.zeros(m, dtype=float),
        ub_vars=np.ones(m, dtype=float),
        n_binary=m,
        var_customers=row_to_ent[problem.var_customer[rem]],
        obj_const=-fixed_u,
        mip_rel_gap=mip_rel_gap,
        time_limit=time_limit,
    )
    elapsed_ms = (time.perf_counter_ns() - t0) / 1e6
    if y is not None:
        x_full[rem] = np.round(y[:m]).astype(int)
        obj = float(u_vec @ x_full)
    else:
        obj = fixed_u

    ub_max = (-lb_min) if lb_min is not None else obj
    return SolverOutcome(
        method=method_name,
        chosen_vars=x_full,
        solver_status=status,
        raw_status_code=raw_code,
        objective_value=obj,
        upper_bound=ub_max,
        optimality_gap_pct=gap_pct,
        solve_ms=elapsed_ms,
        n_binary_vars_original=n_v,
        n_binary_vars_after_prune=m,
    )


def _eval_exact_bertsimas_obj(u_nom: np.ndarray, dev_d: np.ndarray, x: np.ndarray, gamma: float) -> float:
    ad = np.sort(dev_d[x > 0])[::-1]
    gi = int(np.floor(gamma))
    gf = float(gamma - gi)
    pen = float(np.sum(ad[:gi])) + (gf * float(ad[gi]) if gf > 1e-12 and len(ad) > gi else 0.0)
    return float(u_nom @ x) - pen


def solve_robust_bertsimas_sim(
    problem: OptimizationProblem,
    u_nom: np.ndarray,
    dev_d: np.ndarray,
    max_budget: float,
    max_slots: int,
    gamma: float,
    mip_rel_gap: float = 5e-4,
    time_limit: float = 10.0,
) -> SolverOutcome:
    """Kesin Bertsimas & Sim (2003, Teorem 3) dayanıklı optimizasyon çözücüsü (B5)."""
    t0 = time.perf_counter_ns()
    n_v = problem.n_vars
    if n_v == 0:
        return SolverOutcome("robust_bertsimas_sim", np.zeros(0, dtype=int), "OPTIMAL", 0, 0.0, 0.0, 0.0, 0.0, 0, 0)

    d = np.maximum(dev_d, 0.0)
    if gamma <= 1e-12:
        return solve_nominal_milp(problem, u_nom, max_budget, max_slots, "robust_bertsimas_sim", mip_rel_gap, time_limit)

    U_pair = np.vstack([u_nom, u_nom - d])
    active = exact_scenario_safe_prune(problem, U_pair, max_budget, max_slots)
    m = len(active)
    if m == 0:
        return SolverOutcome(
            "robust_bertsimas_sim",
            np.zeros(n_v, dtype=int),
            "OPTIMAL",
            0,
            0.0,
            0.0,
            0.0,
            (time.perf_counter_ns() - t0) / 1e6,
            n_v,
            0,
        )

    u_sub = u_nom[active]
    d_sub = d[active]
    uniq_d = np.unique(np.concatenate([[0.0], d_sub]))

    if len(uniq_d) <= 45 and m <= 120:
        best_obj = -1e18
        best_x = np.zeros(n_v, dtype=int)
        for z_val in uniq_d:
            w = u_nom - np.maximum(0.0, d - float(z_val))
            r = solve_nominal_milp(problem, w, max_budget, max_slots, "b5_sub", mip_rel_gap=mip_rel_gap, time_limit=time_limit)
            val = _eval_exact_bertsimas_obj(u_nom, d, r.chosen_vars, gamma)
            if val > best_obj:
                best_obj = val
                best_x = r.chosen_vars
        elapsed_ms = (time.perf_counter_ns() - t0) / 1e6
        return SolverOutcome(
            method="robust_bertsimas_sim",
            chosen_vars=best_x,
            solver_status="OPTIMAL",
            raw_status_code=0,
            objective_value=best_obj,
            upper_bound=best_obj,
            optimality_gap_pct=0.0,
            solve_ms=elapsed_ms,
            n_binary_vars_original=n_v,
            n_binary_vars_after_prune=m,
            note=f"Exact Theorem-3 Enumeration (Gamma={gamma:.2f})",
        )

    t_start = time.perf_counter()
    A_base, ub_base = _build_base_constraint_matrix(problem, active, max_budget, max_slots)
    lp_bnds = [(0.0, 1.0)] * m

    def eval_lp_upper(z_val: float) -> float:
        w = u_sub - np.maximum(0.0, d_sub - z_val)
        if np.max(w) <= 1e-12:
            return 0.0
        rlp = linprog(c=-w, A_ub=A_base, b_ub=ub_base, bounds=lp_bnds, method="highs")
        return max(0.0, float(-rlp.fun)) if rlp.success else 0.0

    def eval_int_candidate(z_val: float) -> tuple[float, np.ndarray]:
        w = u_nom - np.maximum(0.0, d - z_val)
        rem_t = max(0.3, time_limit - (time.perf_counter() - t_start))
        r = solve_nominal_milp(
            problem,
            w,
            max_budget,
            max_slots,
            "b5_sub",
            mip_rel_gap=max(mip_rel_gap, 5e-4),
            time_limit=min(2.0, rem_t),
        )
        return _eval_exact_bertsimas_obj(u_nom, d, r.chosen_vars, gamma), r.chosen_vars

    z_max = float(np.max(d_sub))
    best_lb = 0.0
    best_x = np.zeros(n_v, dtype=int)
    pos_d = d_sub[d_sub > 0]
    probe_zs = sorted(
        (set(float(np.quantile(pos_d, q)) for q in (0.15, 0.35, 0.55, 0.75, 0.90)) if len(pos_d) > 0 else set())
        | {0.0, z_max}
    )
    best_lp_z = 0.0
    best_lp_val = -1e18
    lp_cache: dict[float, float] = {}
    for zp in probe_zs:
        lpv = eval_lp_upper(zp)
        lp_cache[zp] = lpv
        if -gamma * zp + lpv > best_lp_val:
            best_lp_val = -gamma * zp + lpv
            best_lp_z = zp

    for z_try in (best_lp_z, 0.0, z_max):
        if (time.perf_counter() - t_start) >= time_limit * 0.8:
            break
        val_i, x_i = eval_int_candidate(z_try)
        if val_i > best_lb:
            best_lb = val_i
            best_x = x_i

    sorted_probes = sorted(lp_cache.keys())
    heap: list[tuple[float, float, float, float]] = []
    for zL, zR in zip(sorted_probes[:-1], sorted_probes[1:]):
        ub_seg = -gamma * zL + lp_cache[zR]
        if ub_seg > best_lb + 1e-6:
            heapq.heappush(heap, (-ub_seg, zL, zR, lp_cache[zR]))

    status = "OPTIMAL"
    raw_code = 0
    int_evals = 3
    while heap:
        neg_ub, zL, zR, lp_R = heapq.heappop(heap)
        global_ub = max(best_lb, -neg_ub)
        rel_gap = max(0.0, global_ub - best_lb) / max(abs(global_ub), 1e-9)
        if rel_gap <= mip_rel_gap + 1e-9 or (zR - zL) <= 1e-5:
            status = "OPTIMAL"
            raw_code = 0
            break
        if (time.perf_counter() - t_start) >= time_limit:
            heapq.heappush(heap, (neg_ub, zL, zR, lp_R))
            status = "TIME_LIMIT_FEASIBLE"
            raw_code = 1
            break
        zM = 0.5 * (zL + zR)
        lp_M = eval_lp_upper(zM)
        if -gamma * zM + lp_M > best_lb + 1e-4 and int_evals < 12:
            val_m, x_m = eval_int_candidate(zM)
            int_evals += 1
            if val_m > best_lb:
                best_lb = val_m
                best_x = x_m
        ub_left = -gamma * zL + lp_M
        ub_right = -gamma * zM + lp_R
        if ub_left > best_lb + 1e-6:
            heapq.heappush(heap, (-ub_left, zL, zM, lp_M))
        if ub_right > best_lb + 1e-6:
            heapq.heappush(heap, (-ub_right, zM, zR, lp_R))

    global_ub = max(best_lb, -heap[0][0]) if heap else best_lb
    gap_pct = round(max(0.0, (global_ub - best_lb) / max(abs(global_ub), 1e-9)) * 100.0, 4)
    if gap_pct <= mip_rel_gap * 100.0 + 1e-4:
        status = "OPTIMAL"
        raw_code = 0

    return SolverOutcome(
        method="robust_bertsimas_sim",
        chosen_vars=best_x,
        solver_status=status,
        raw_status_code=raw_code,
        objective_value=best_lb,
        upper_bound=global_ub,
        optimality_gap_pct=gap_pct,
        solve_ms=(time.perf_counter_ns() - t0) / 1e6,
        n_binary_vars_original=n_v,
        n_binary_vars_after_prune=m,
        note=f"Exact Theorem-3 BnB (Gamma={gamma:.2f})",
    )


def solve_cvar_utility(
    problem: OptimizationProblem,
    U_plan: np.ndarray,
    max_budget: float,
    max_slots: int,
    alpha_tail: float = 0.10,
    cvar_weight: float = 0.25,
    mip_rel_gap: float = 5e-4,
    time_limit: float = 10.0,
) -> SolverOutcome:
    """Standart Rockafellar-Uryasev (2000) Ortalama-CVaR Fayda Stokastik MILP çözücüsü (B6)."""
    t0 = time.perf_counter_ns()
    n_v = problem.n_vars
    K = U_plan.shape[0]
    if n_v == 0 or K == 0:
        return SolverOutcome("cvar_utility", np.zeros(n_v, dtype=int), "OPTIMAL", 0, 0.0, 0.0, 0.0, 0.0, n_v, 0)

    active = exact_scenario_safe_prune(problem, U_plan, max_budget, max_slots)
    fixed_one, rem = _exact_zero_resource_split(problem, U_plan, active)
    m = len(rem)

    x_full = np.zeros(n_v, dtype=int)
    if len(fixed_one) > 0:
        x_full[fixed_one] = 1
    fixed_scen_u = np.sum(U_plan[:, fixed_one], axis=1) if len(fixed_one) > 0 else np.zeros(K, dtype=float)

    if m == 0:
        su = fixed_scen_u
        s_u = np.sort(su)
        kt = alpha_tail * K
        nf = int(np.floor(kt))
        fr = kt - nf
        cvar_u = (float(np.sum(s_u[:nf])) + (fr * float(s_u[nf]) if fr > 1e-12 and nf < K else 0.0)) / kt
        obj = (1.0 - cvar_weight) * float(np.mean(su)) + cvar_weight * cvar_u
        return SolverOutcome("cvar_utility", x_full, "OPTIMAL", 0, obj, obj, 0.0, (time.perf_counter_ns() - t0) / 1e6, n_v, 0)

    A_base, ub_base = _build_base_constraint_matrix(problem, rem, max_budget, max_slots)
    U_sub = U_plan[:, rem]
    mean_u = np.mean(U_sub, axis=0)
    fixed_mean = float(np.mean(fixed_scen_u))

    n_tot = m + 1 + K
    c_obj = np.zeros(n_tot, dtype=float)
    c_obj[:m] = -(1.0 - cvar_weight) * mean_u
    c_obj[m] = -cvar_weight
    c_obj[m + 1 :] = cvar_weight / (alpha_tail * K)

    lb = np.zeros(n_tot, dtype=float)
    lb[m] = -np.inf
    ub_vars = np.full(n_tot, np.inf, dtype=float)
    ub_vars[:m] = 1.0

    A_top = sparse.hstack([A_base, sparse.csc_matrix((A_base.shape[0], 1 + K))], format="csc")
    A_bot = sparse.hstack(
        [sparse.csc_matrix(-U_sub), sparse.csc_matrix(np.ones((K, 1))), -sparse.eye(K, format="csc")],
        format="csc",
    )
    A_all = sparse.vstack([A_top, A_bot], format="csc")
    ub_all = np.concatenate([ub_base, fixed_scen_u])

    row_to_ent, _, _ = _entity_groups(problem)
    y, status, raw_code, lb_min, gap_pct = _solve_certified_milp(
        c_obj=c_obj,
        A_all=A_all,
        ub_all=ub_all,
        lb_vars=lb,
        ub_vars=ub_vars,
        n_binary=m,
        var_customers=row_to_ent[problem.var_customer[rem]],
        obj_const=-(1.0 - cvar_weight) * fixed_mean,
        mip_rel_gap=mip_rel_gap,
        time_limit=time_limit,
    )
    elapsed_ms = (time.perf_counter_ns() - t0) / 1e6
    if y is not None:
        x_act = np.round(y[:m]).astype(int)
        x_full[rem] = x_act
        scen_u = fixed_scen_u + (U_sub @ x_act)
        sorted_u = np.sort(scen_u)
        k_tail = alpha_tail * K
        n_full = int(np.floor(k_tail))
        frac = k_tail - n_full
        tail_sum = float(np.sum(sorted_u[:n_full])) + (frac * float(sorted_u[n_full]) if frac > 1e-12 and n_full < K else 0.0)
        obj = (1.0 - cvar_weight) * float(np.mean(scen_u)) + cvar_weight * (tail_sum / k_tail)
    else:
        obj = 0.0

    ub_max = (-lb_min) if lb_min is not None else obj
    return SolverOutcome(
        method="cvar_utility",
        chosen_vars=x_full,
        solver_status=status,
        raw_status_code=raw_code,
        objective_value=obj,
        upper_bound=ub_max,
        optimality_gap_pct=gap_pct,
        solve_ms=elapsed_ms,
        n_binary_vars_original=n_v,
        n_binary_vars_after_prune=m,
        note=f"CVaR-Utility (alpha={alpha_tail}, weight={cvar_weight}, K={K})",
    )


def _solve_legacy_rule_vars(
    items: list[dict[str, Any]],
    bundles: list[dict[str, Any]],
    problem: OptimizationProblem,
    cfg: ScenarioConstraints,
) -> tuple[np.ndarray, dict[int, str], dict[int, bool]]:
    """Referans yöntem (legacy_risk_rule): tek seçenekli kural + taşma hâlinde rehbere uyarlama."""
    risk_rank_map = {"Yüksek": 3, "Orta": 2, "Düşük": 1}
    indexed = list(enumerate(items))
    indexed.sort(
        key=lambda pair: (
            -(risk_rank_map.get(str(pair[1]["churn"].get("risk_level")), 0)),
            -(float(pair[1]["churn"].get("churn_probability") or 0.0)),
            -(int((pair[1]["loyalty"].get("plan_priority") or {}).get("rank") or 0)),
            -(float(pair[1]["loyalty"].get("combined_loyalty_score") or 0.0)),
        )
    )

    rem_b = max(float(cfg.max_budget_try), 0.0)
    rem_s = max(int(cfg.max_support_slots), 0)
    x = np.zeros(problem.n_vars, dtype=int)
    legacy_rationales: dict[int, str] = {}
    legacy_downgraded: dict[int, bool] = {}

    for idx, item in indexed:
        bundle = bundles[idx]
        if bundle["status"] != "eligible":
            continue
        offer, _, rationale = _select_candidate_offer(
            item["record"],
            item["churn"],
            item["loyalty"],
            item["laya"],
            cfg,
        )
        if offer is None:
            continue

        code = str(offer["offer_code"])
        cost = float(offer["estimated_cost_try"])
        slots = int(offer["support_slots_required"])
        downgraded = False

        if cost > rem_b + 1e-9 or slots > rem_s:
            code = "guided_reengagement"
            cost = 0.0
            slots = 0
            downgraded = True
            rationale = (
                f"{rationale} (Senaryo bütçe/destek kapasitesi sınırı nedeniyle "
                "sıfır maliyetli kullanım rehberi önerisine uyarlandı.)"
            )

        for v in problem.customer_vars[idx]:
            if problem.var_offer_code[v] == code:
                x[v] = 1
                rem_b = round(rem_b - cost, 6)
                rem_s -= slots
                legacy_rationales[idx] = rationale
                legacy_downgraded[idx] = downgraded
                break

    return x, legacy_rationales, legacy_downgraded


# ---------------------------------------------------------------------------
# Birleşik Açıklanabilir Optimizasyon Arayüzü
# ---------------------------------------------------------------------------

def _elimination_reason(
    cand: CandidateOffer,
    chosen: CandidateOffer | None,
    rem_budget: float,
    rem_slots: int,
    max_budget: float,
    max_slots: int,
) -> str:
    if cand.expected_net_benefit_try <= 0.0:
        return "Negatif veya sıfır beklenen net fayda nedeniyle elendi."

    if chosen is not None and chosen.offer_code == cand.offer_code:
        return "Seçildi."

    # Bir alternatifin uygulanabilirliği değerlendirilirken seçilen teklifin tükettiği kaynaklar geri kazanılır.
    avail_budget = rem_budget + (chosen.estimated_cost_try if chosen is not None else 0.0)
    avail_slots = rem_slots + (chosen.support_slots_required if chosen is not None else 0)

    budget_blocked = cand.estimated_cost_try > max_budget + 1e-9 or cand.estimated_cost_try > avail_budget + 1e-9
    slot_blocked = cand.support_slots_required > max_slots or cand.support_slots_required > avail_slots

    better_than_chosen = (
        chosen is None
        or cand.expected_net_benefit_try > chosen.expected_net_benefit_try + 1e-9
    )
    if better_than_chosen and (budget_blocked or slot_blocked):
        if budget_blocked and slot_blocked:
            return "Bütçe ve destek kapasitesi sınırı nedeniyle elendi."
        if budget_blocked:
            return "Bütçe sınırı nedeniyle elendi."
        return "Destek kapasitesi dolduğu için elendi."

    return "Seçilen müdahalenin beklenen net faydası veya değer/maliyet verimliliği daha yüksek olduğu için elendi."


def _deduplicate_and_select_latest_snapshots(
    items: list[dict[str, Any]],
    bundles: list[dict[str, Any]],
) -> tuple[int, int]:
    """Aynı tarihli mükerrer kayıtları reddeder ve her abone için yalnızca en güncel kaydı tutar."""
    seen_pairs: set[tuple[str, str]] = set()
    sub_entries: dict[str, list[tuple[int, date | None, str]]] = {}
    duplicate_rejected = 0
    historical_skipped = 0

    for idx, item in enumerate(items):
        rec = item["record"]
        sub_id = str(rec.get("subscriber_id") or "").strip()
        snap_str = str(rec.get("snapshot_date") or "").strip()
        if not sub_id:
            continue

        if snap_str and (sub_id, snap_str) in seen_pairs:
            duplicate_rejected += 1
            bundles[idx] = {
                "status": "duplicate_snapshot",
                "invalid_reason": (
                    f"Aynı abone ('{sub_id}') ve aynı kayıt tarihi ('{snap_str}') "
                    "için mükerrer kayıt reddedildi."
                ),
                "subscriber_economic_value_try": bundles[idx]["subscriber_economic_value_try"],
                "signals": bundles[idx]["signals"],
                "candidates": [],
            }
            continue

        if snap_str:
            seen_pairs.add((sub_id, snap_str))

        try:
            snap_dt: date | None = date.fromisoformat(snap_str) if snap_str else None
        except ValueError:
            snap_dt = None
        sub_entries.setdefault(sub_id, []).append((idx, snap_dt, snap_str))

    for sub_id, entries in sub_entries.items():
        if len(entries) <= 1:
            continue
        latest_idx, _, latest_str = max(
            entries,
            key=lambda e: (e[1] if e[1] is not None else date.min, -e[0]),
        )
        for idx, _, snap_str in entries:
            if idx == latest_idx:
                continue
            if bundles[idx]["status"] in ("eligible", "no_trigger"):
                historical_skipped += 1
                bundles[idx] = {
                    "status": "historical_snapshot",
                    "invalid_reason": (
                        f"Abone '{sub_id}' için daha güncel kayıt ({latest_str}) bulunduğundan "
                        f"geçmiş tarihli ({snap_str}) kayda müdahale önerilmedi."
                    ),
                    "subscriber_economic_value_try": bundles[idx]["subscriber_economic_value_try"],
                    "signals": bundles[idx]["signals"],
                    "candidates": [],
                }

    return duplicate_rejected, historical_skipped


def optimize_interventions(
    items: list[dict[str, Any]],
    constraints: ScenarioConstraints | None = None,
    selection_method: str = "value_cost_greedy",
    nlp_posterior: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Tüm aboneler için çoklu müdahale alternatifi üretir, net fayda hesaplar ve kısıtlar altında seçer."""
    if selection_method not in SUPPORTED_SELECTION_METHODS:
        raise ValueError(
            f"Desteklenmeyen seçim yöntemi: '{selection_method}'. "
            f"Geçerli yöntemler: {', '.join(SUPPORTED_SELECTION_METHODS)}."
        )

    cfg = ScenarioConstraints() if constraints is None else constraints
    posterior = load_dev_nlp_posterior() if nlp_posterior is None else nlp_posterior
    max_budget = max(float(cfg.max_budget_try), 0.0)
    max_slots = max(int(cfg.max_support_slots), 0)

    bundles = [
        build_candidate_offers(
            record=item["record"],
            churn_result=item["churn"],
            loyalty_result=item["loyalty"],
            laya_result=item["laya"],
            constraints=cfg,
            nlp_posterior=posterior,
        )
        for item in items
    ]
    duplicate_rejected_count, historical_skipped_count = _deduplicate_and_select_latest_snapshots(
        items, bundles
    )
    subscriber_ids = tuple(
        str(item["record"].get("subscriber_id") or "").strip() or f"__row_{i}"
        for i, item in enumerate(items)
    )
    problem, var_to_offer = build_optimization_problem(bundles, subscriber_ids=subscriber_ids)

    t0 = time.perf_counter()
    legacy_rationales: dict[int, str] = {}
    legacy_downgraded: dict[int, bool] = {}

    if selection_method == "value_cost_greedy":
        outcome = solve_value_cost_greedy(problem, max_budget=max_budget, max_slots=max_slots)
    elif selection_method == "risk_priority_multi_offer":
        p_hat = np.array(
            [float(item["churn"].get("churn_probability") or 0.0) for item in items],
            dtype=float,
        )
        plan_prices = np.array(
            [
                float(cfg.plan_monthly_prices.get(str(item["record"].get("subscription_plan") or "").strip(), 0.0))
                for item in items
            ],
            dtype=float,
        )
        outcome = solve_risk_priority_multi_offer(problem, p_hat, plan_prices, max_budget=max_budget, max_slots=max_slots)
    elif selection_method == "nominal_milp":
        outcome = solve_nominal_milp(problem, max_budget=max_budget, max_slots=max_slots)
    else:
        x_leg, legacy_rationales, legacy_downgraded = _solve_legacy_rule_vars(items, bundles, problem, cfg)
        obj_leg = float(problem.nominal_utility @ x_leg) if problem.n_vars > 0 else 0.0
        outcome = SolverOutcome(
            method="legacy_risk_rule",
            chosen_vars=x_leg,
            solver_status="HEURISTIC",
            raw_status_code=0,
            objective_value=obj_leg,
            upper_bound=None,
            optimality_gap_pct=None,
            solve_ms=(time.perf_counter() - t0) * 1000.0,
            n_binary_vars_original=problem.n_vars,
            n_binary_vars_after_prune=problem.n_vars,
        )

    audit = audit_allocation_constraints(
        outcome.chosen_vars,
        problem,
        max_budget=max_budget,
        max_slots=max_slots,
        utility_vec=(None if selection_method == "legacy_risk_rule" else problem.nominal_utility),
    )
    if (
        audit["budget_violation"] > 0
        or audit["slot_violation"] > 0
        or audit["multi_offer_violation"] > 0
        or audit["ineligible_violation"] > 0
        or (selection_method != "legacy_risk_rule" and audit["negative_utility_assignments"] > 0)
    ):
        raise RuntimeError(f"Optimizasyon sert kısıt ihlali tespit edildi: {audit}")

    used_budget = round(float(audit["budget_used"]), 2)
    remaining_budget = round(max_budget - used_budget, 2)
    used_slots = int(audit["slots_used"])
    remaining_slots = max_slots - used_slots

    chosen_var_for_customer: dict[int, int] = {}
    for v in np.nonzero(outcome.chosen_vars > 0)[0]:
        chosen_var_for_customer[int(problem.var_customer[v])] = int(v)

    recommendations: list[dict[str, Any]] = []
    downgraded_count = 0
    skipped_negative_ev_count = 0
    no_eligible_count = 0
    total_expected_net_benefit = 0.0

    for idx, bundle in enumerate(bundles):
        candidates: list[CandidateOffer] = bundle["candidates"]
        signals: list[str] = bundle["signals"]
        sub_val = float(bundle["subscriber_economic_value_try"])

        if bundle["status"] != "eligible":
            no_eligible_count += 1
            reason_msg = str(bundle["invalid_reason"] or NO_INTERVENTION_MESSAGE)
            special_impact: str | None = None
            if bundle["status"] == "historical_snapshot":
                special_impact = (
                    "Abone başına en fazla bir müdahale kuralı gereği yalnızca en güncel kayıt "
                    "optimizasyona dahil edildi."
                )
            elif bundle["status"] == "duplicate_snapshot":
                special_impact = "Aynı tarihli mükerrer abone kaydı reddedildi."
            recommendations.append(
                {
                    "has_recommendation": False,
                    "offer_code": None,
                    "offer_title": None,
                    "estimated_cost_try": 0.0,
                    "support_slots_required": 0,
                    "support_opportunity_cost_try": 0.0,
                    "total_economic_cost_try": 0.0,
                    "expected_economic_benefit_try": 0.0,
                    "expected_net_benefit_try": 0.0,
                    "subscriber_economic_value_try": sub_val,
                    "based_on_signals": signals,
                    "rationale": reason_msg,
                    "selection_method": selection_method,
                    "constraint_applied": False,
                    "constraint_impact": special_impact,
                    "evaluated_alternatives": [],
                    "eliminated_alternatives": [],
                    "message": reason_msg,
                }
            )
            continue

        chosen_v = chosen_var_for_customer.get(idx)
        chosen_cand = var_to_offer[chosen_v] if chosen_v is not None else None

        positive_cands = [c for c in candidates if c.expected_net_benefit_try > 0.0]
        best_pos = max(positive_cands, key=lambda c: c.expected_net_benefit_try) if positive_cands else None

        constraint_applied = False
        constraint_impact: str | None = None

        if selection_method == "legacy_risk_rule" and legacy_downgraded.get(idx, False):
            constraint_applied = True
            constraint_impact = "Bütçe veya destek kapasitesi sınırı nedeniyle sıfır maliyetli kullanım rehberine uyarlandı."
        elif best_pos is not None and (chosen_cand is None or chosen_cand.offer_code != best_pos.offer_code):
            avail_budget = remaining_budget + (chosen_cand.estimated_cost_try if chosen_cand is not None else 0.0)
            avail_slots = remaining_slots + (chosen_cand.support_slots_required if chosen_cand is not None else 0)
            b_block = best_pos.estimated_cost_try > max_budget + 1e-9 or best_pos.estimated_cost_try > avail_budget + 1e-9
            s_block = best_pos.support_slots_required > max_slots or best_pos.support_slots_required > avail_slots
            if b_block and s_block:
                constraint_applied = True
                constraint_impact = (
                    f"Bütçe ve destek kapasitesi kısıtı nedeniyle '{best_pos.offer_title}' yerine "
                    + (f"'{chosen_cand.offer_title}' seçildi." if chosen_cand else "müdahale yapılmadı.")
                )
            elif b_block:
                constraint_applied = True
                constraint_impact = (
                    f"Bütçe kısıtı nedeniyle '{best_pos.offer_title}' yerine "
                    + (f"'{chosen_cand.offer_title}' seçildi." if chosen_cand else "müdahale yapılmadı.")
                )
            elif s_block:
                constraint_applied = True
                constraint_impact = (
                    f"Destek kapasitesi kısıtı nedeniyle '{best_pos.offer_title}' yerine "
                    + (f"'{chosen_cand.offer_title}' seçildi." if chosen_cand else "müdahale yapılmadı.")
                )

        if constraint_applied:
            downgraded_count += 1

        evaluated_list: list[dict[str, Any]] = []
        eliminated_list: list[dict[str, Any]] = []
        for cand in candidates:
            is_chosen = chosen_cand is not None and cand.offer_code == chosen_cand.offer_code
            reason = (
                "Seçildi."
                if is_chosen
                else _elimination_reason(
                    cand=cand,
                    chosen=chosen_cand,
                    rem_budget=remaining_budget,
                    rem_slots=remaining_slots,
                    max_budget=max_budget,
                    max_slots=max_slots,
                )
            )
            entry = cand.to_dict()
            entry["selected"] = is_chosen
            entry["elimination_reason"] = None if is_chosen else reason
            evaluated_list.append(entry)
            if not is_chosen:
                eliminated_list.append(
                    {
                        "offer_code": cand.offer_code,
                        "offer_title": cand.offer_title,
                        "expected_economic_benefit_try": cand.expected_economic_benefit_try,
                        "expected_net_benefit_try": cand.expected_net_benefit_try,
                        "estimated_cost_try": cand.estimated_cost_try,
                        "support_slots_required": cand.support_slots_required,
                        "elimination_reason": reason,
                    }
                )

        if chosen_cand is None:
            if not positive_cands:
                skipped_negative_ev_count += 1
                no_choice_msg = "Uygun alternatiflerin beklenen net ekonomik faydası pozitif olmadığı için müdahale önerilmedi."
            elif constraint_applied and constraint_impact:
                no_choice_msg = constraint_impact
            else:
                no_choice_msg = "Kaynak kısıtları altında uygun pozitif faydalı müdahale atanmadığı için müdahale önerilmedi."

            recommendations.append(
                {
                    "has_recommendation": False,
                    "offer_code": None,
                    "offer_title": None,
                    "estimated_cost_try": 0.0,
                    "support_slots_required": 0,
                    "support_opportunity_cost_try": 0.0,
                    "total_economic_cost_try": 0.0,
                    "expected_economic_benefit_try": 0.0,
                    "expected_net_benefit_try": 0.0,
                    "subscriber_economic_value_try": sub_val,
                    "based_on_signals": signals,
                    "rationale": no_choice_msg,
                    "selection_method": selection_method,
                    "constraint_applied": constraint_applied,
                    "constraint_impact": constraint_impact,
                    "evaluated_alternatives": evaluated_list,
                    "eliminated_alternatives": eliminated_list,
                    "message": no_choice_msg,
                }
            )
            continue

        total_expected_net_benefit += chosen_cand.expected_net_benefit_try
        rationale_text = legacy_rationales.get(idx, chosen_cand.rationale)
        if selection_method != "legacy_risk_rule" and constraint_applied and constraint_impact:
            rationale_text = f"{rationale_text} ({constraint_impact})"

        recommendations.append(
            {
                "has_recommendation": True,
                "offer_code": chosen_cand.offer_code,
                "offer_title": chosen_cand.offer_title,
                "estimated_cost_try": chosen_cand.estimated_cost_try,
                "support_slots_required": chosen_cand.support_slots_required,
                "support_opportunity_cost_try": chosen_cand.support_opportunity_cost_try,
                "total_economic_cost_try": chosen_cand.total_economic_cost_try,
                "expected_economic_benefit_try": chosen_cand.expected_economic_benefit_try,
                "expected_net_benefit_try": chosen_cand.expected_net_benefit_try,
                "subscriber_economic_value_try": sub_val,
                "based_on_signals": signals,
                "rationale": rationale_text,
                "selection_method": selection_method,
                "constraint_applied": constraint_applied,
                "constraint_impact": constraint_impact,
                "evaluated_alternatives": evaluated_list,
                "eliminated_alternatives": eliminated_list,
                "message": chosen_cand.offer_title,
            }
        )

    budget_summary = {
        "selection_method": selection_method,
        "max_budget_try": max_budget,
        "used_budget_try": used_budget,
        "remaining_budget_try": remaining_budget,
        "max_support_slots": max_slots,
        "used_support_slots": used_slots,
        "remaining_support_slots": remaining_slots,
        "downgraded_due_to_constraints": downgraded_count,
        "total_expected_net_benefit_try": round(total_expected_net_benefit, 2),
        "skipped_negative_net_benefit_count": skipped_negative_ev_count,
        "no_eligible_offer_count": no_eligible_count,
        "duplicate_snapshot_rejected_count": duplicate_rejected_count,
        "historical_snapshots_skipped_count": historical_skipped_count,
        "constraint_violations": audit["total_violations"],
        "duplicate_subscriber_violation": audit["duplicate_subscriber_violation"],
        "negative_utility_assignments": audit["negative_utility_assignments"],
        "solve_ms": round(outcome.solve_ms, 3),
        "economic_assumptions": {
            "gross_contribution_margin": cfg.gross_contribution_margin,
            "retention_horizon_months": cfg.retention_horizon_months,
            "support_slot_opportunity_cost_try": cfg.support_slot_opportunity_cost_try,
            "guided_reengagement_ops_cost_try": cfg.guided_reengagement_ops_cost_try,
            "effectiveness_priors_source": "Değiştirilebilir sentetik senaryo varsayımları (gerçek A/B verisi değildir).",
        },
        "followup_settings": {
            "configurable": True,
            "followup_window_start_rule": cfg.followup_window_start_rule,
            "followup_window_days": cfg.followup_window_days,
        },
    }
    return recommendations, budget_summary
