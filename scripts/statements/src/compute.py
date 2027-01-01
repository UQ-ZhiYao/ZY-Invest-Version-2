"""
Pure calculation helpers — no network calls, easy to unit test.

These mirror the logic already used client-side (see assets/js/principal-admin.js
and assets/js/distributions-admin.js) so the generated statements match what the
admin console shows, just computed once more server-side for the PDF.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass


def net_units_asof(capital_injections: list[dict], asof: dt.date, uid: str | None = None) -> float:
    """Net approved units for one investor (or the whole fund if uid is None)
    as at `asof` (inclusive) — Subscriptions add, Redemptions subtract.
    Mirrors distributions-admin.js:computeFundUnits().
    """
    net = 0.0
    for r in capital_injections:
        if r.get("status") != "Approved":
            continue
        if uid is not None and r.get("uid") != uid:
            continue
        d = _parse_date(r["date"])
        if d > asof:
            continue
        units = float(r.get("units") or 0)
        net += units if r.get("type") == "Subscription" else -units
    return max(0.0, net)


def net_cost_asof(capital_injections: list[dict], asof: dt.date, uid: str) -> float:
    """Net cost basis (sum of subscription amounts minus redemption amounts) for
    one investor as at `asof` (inclusive)."""
    net = 0.0
    for r in capital_injections:
        if r.get("status") != "Approved" or r.get("uid") != uid:
            continue
        d = _parse_date(r["date"])
        if d > asof:
            continue
        amt = float(r.get("amount") or 0)
        net += amt if r.get("type") == "Subscription" else -amt
    return net


def account_id(account_type: str, issued_date: dt.date) -> str:
    """Reproduces the template's InvProfile[Account ID] calculated column:
    LEFT(AccountType,1) & "A00" & YY & MM & DD of the issued date."""
    prefix = (account_type or "D")[:1].upper()
    return f"{prefix}A00{issued_date.strftime('%y%m%d')}"


def xirr(cashflows: list[tuple[dt.date, float]]) -> float | None:
    """Annualized IRR for dated cashflows via bisection (the template's
    "Annualized Performance*" footnote references Newton's method, but this
    mirrors the bisection solver in assets/js/portal/shell.js — see its
    comment for why). Returns None if it fails to converge (e.g. all
    cashflows same sign, or no root in the bounded domain) — callers should
    render that as "-" rather than a fabricated number.
    """
    if len(cashflows) < 2:
        return None
    t0 = min(d for d, _ in cashflows)

    has_pos = any(cf > 0 for _, cf in cashflows)
    has_neg = any(cf < 0 for _, cf in cashflows)
    if not has_pos or not has_neg:
        return None

    # A span under 30 days annualizes into a meaningless number (a tiny
    # real return compounds into an astronomical percentage) — bail out.
    max_years = max((d - t0).days / 365.0 for d, _ in cashflows)
    if max_years < 30 / 365:
        return None

    def npv(rate: float) -> float:
        return sum(cf / (1 + rate) ** ((d - t0).days / 365.0) for d, cf in cashflows)

    # Bisection over a bounded rate domain (-99.9% .. +10,000% annualized)
    # instead of Newton's method: npv(rate) flattens out and its derivative
    # goes near-singular as rate approaches -100% (the asymptote every
    # near-total-loss IRR approaches), which previously let Newton's method
    # run away to an absurd, meaningless rate for a huge-loss cashflow
    # pattern. Bisection only needs the endpoints to bracket a root
    # (opposite signs) to guarantee converging to one within the bound.
    lo, hi = -0.999, 100.0
    f_lo, f_hi = npv(lo), npv(hi)
    if not (math.isfinite(f_lo) and math.isfinite(f_hi)) or f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if not math.isfinite(f_mid):
            return None
        if f_lo * f_mid <= 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
        if hi - lo < 1e-10:
            break
    rate = (lo + hi) / 2
    return rate if math.isfinite(rate) else None


def _parse_date(v) -> dt.date:
    if isinstance(v, dt.date):
        return v
    return dt.datetime.strptime(str(v)[:10], "%Y-%m-%d").date()


@dataclass
class InvestorAddress:
    line1: str
    line2: str
    line3: str

    @classmethod
    def from_profile(cls, p: dict) -> "InvestorAddress":
        # `profiles` stores one free-text address field (no Taman/Postcode split
        # like the template's InvProfile table) — split on commas, best-effort.
        parts = [s.strip() for s in (p.get("address") or "").split(",") if s.strip()]
        parts += ["", "", ""]
        return cls(parts[0], parts[1], parts[2])
