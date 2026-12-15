"""Planning logic for the battery (no Home Assistant imports, testable on its own).

Method: dynamic programming over the battery content (steps of 0.05 kWh).
For every quarter the planner chooses charge, nothing or discharge so that the total
energy bill until the end of the known prices is minimal:
  - charging costs purchase price / efficiency per kWh in the battery;
  - discharging to own consumption saves the purchase price, exporting yields the
    feed-in price (only in quarters above the sell price); every kWh out of the battery
    costs wear + discharge margin;
  - energy still in the battery at the end is worth what it would cost to recharge
    it in the cheapest quarters.
Because the whole horizon is considered at once, the battery only charges during the day
what is needed if charging is cheaper at night.

The discharge price is the value of 1 kWh in the battery (what it still saves later or
what recharging costs) + wear + margin: above it the battery discharges.
"""
from __future__ import annotations

import bisect
import re
from collections.abc import Callable

import numpy as np
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

Q = 900  # seconds per quarter
EPS = 1e-6
HISTORY_QUARTERS = 96  # 24 hours of history in the chart series
STEP = 0.05  # kWh per rekenstap


def q_start(ts: float) -> int:
    """Start of the quarter (epoch seconds)."""
    return int(ts // Q * Q)


# ---------------------------------------------------------------- profiel
@dataclass
class Profile:
    """Consumption profile: blocks (from hour, to hour, kW) and a rest value."""

    blocks: list[tuple[float, float, float]] = field(default_factory=list)
    rest: float = 0.0


_BLOCK = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*-\s*(\d{1,2})(?::(\d{2}))?\s*=\s*([\d.,]+)$")
_REST = re.compile(r"^(\*|rest)\s*=\s*([\d.,]+)$", re.IGNORECASE)


def parse_profile(text: str | None) -> tuple[Profile, list[str]]:
    """Parse '07-10=1.5; 17:30-19=2.5; 22-07=1.0; *=0.4'. Returns (profile, errors)."""
    prof = Profile()
    errors: list[str] = []
    for part in re.split(r"[;\n|]", text or ""):
        seg = part.strip()
        if not seg:
            continue
        try:
            if m := _REST.match(seg):
                prof.rest = float(m[2].replace(",", "."))
                continue
            if m := _BLOCK.match(seg):
                start = int(m[1]) + int(m[2] or 0) / 60
                end = int(m[3]) + int(m[4] or 0) / 60
                if start > 24 or end > 24:
                    raise ValueError
                prof.blocks.append((start, end, float(m[5].replace(",", "."))))
                continue
        except ValueError:
            pass
        errors.append(seg)
    return prof, errors


def profile_kw(prof: Profile, local: datetime) -> float:
    """Expected consumption (kW) at a local time."""
    h = local.hour + local.minute / 60
    for start, end, kw in prof.blocks:
        hit = (start <= h < end) if start < end else (h >= start or h < end)
        if hit:
            return kw
    return prof.rest


# ---------------------------------------------------------------- prijzen
_START_KEYS = ("start_date", "start", "from", "datetime", "time", "startsAt")
_END_KEYS = ("end_date", "end", "till", "endsAt")
_PRICE_KEYS = ("price", "value", "total", "electricity_price", "price_eur")


def _ts(value: Any, tz: tzinfo) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e11 else float(value)
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.timestamp()


def _eur(entry: dict) -> float | None:
    pti = entry.get("price_tax_included")
    if isinstance(pti, dict) and pti.get("amount") is not None:
        try:
            return float(pti["amount"]) / 1e7  # Zonneplan
        except (TypeError, ValueError):
            return None
    for key in _PRICE_KEYS:
        if entry.get(key) is not None:
            try:
                val = float(entry[key])
            except (TypeError, ValueError):
                return None
            break
    else:
        return None
    if abs(val) > 1000:
        return val / 1e7  # Zonneplan units
    if abs(val) > 5:
        return val / 100  # cent/kWh
    return val  # EUR/kWh


def read_prices(attributes: dict, tz: tzinfo) -> dict[int, float]:
    """Quarter-hour prices (EUR/kWh) from the attributes of a price sensor.

    Supports Zonneplan (forecast) and generic lists with start/end +
    price/value (Nordpool raw_today/raw_tomorrow, EnergyZero, Tibber, ...).
    Hourly prices are split into quarters.
    """
    out: dict[int, float] = {}
    for val in attributes.values():
        if not isinstance(val, (list, tuple)):
            continue
        for entry in val:
            if not isinstance(entry, dict):
                continue
            start = _ts(next((entry[k] for k in _START_KEYS if entry.get(k) is not None), None), tz)
            price = _eur(entry)
            if start is None or price is None:
                continue
            end = _ts(next((entry[k] for k in _END_KEYS if entry.get(k) is not None), None), tz)
            if end is None or end <= start:
                end = start + Q
            t = q_start(start)
            while t < end:
                out[t] = price
                t += Q
    return out


# ---------------------------------------------------------------- stored energy cost
@dataclass
class CostState:
    """Weighted average stored energy cost (EUR per kWh IN the battery).

    On every SOC rise the energy is added at the cost of that moment;
    discharging does not change the average.
    """

    avg: float | None = None
    kwh: float | None = None
    t: float | None = None  # time of the last processed state
    source: str = "none"  # history / live / manual

    def step(
        self,
        e: float,
        ts: float,
        unit_cost_fn: Callable[[float, float, float], float | None],
        value_fn: Callable[[float], float | None] | None = None,
        wear: float = 0.0,
    ) -> tuple[float, float] | None:
        """Process a new battery content e (kWh) at time ts.

        unit_cost_fn(delta_kwh, hours, mid_time) returns the cost per kWh in the
        battery for a rise (None = unknown, not counted).
        value_fn(time) returns what a kWh out of the battery is worth at that moment
        (the purchase price, or the feed-in price while selling). When discharging, step
        returns (savings EUR, kWh): kWh x (value - cost - wear).
        """
        result = None
        if self.kwh is not None and self.t is not None and ts > self.t:
            delta = e - self.kwh
            mid = (ts + self.t) / 2
            if delta > 0.01:
                unit = unit_cost_fn(delta, (ts - self.t) / 3600, mid)
                if unit is not None:
                    if self.avg is None or self.kwh < 0.05:
                        self.avg = unit
                    else:
                        self.avg = (self.avg * self.kwh + unit * delta) / (self.kwh + delta)
            elif delta < -0.01 and value_fn is not None and self.avg is not None:
                value = interval_price(value_fn, self.t, ts)
                if value is not None:
                    result = (-delta * (value - self.avg - wear), -delta)
        self.kwh = e
        self.t = ts
        return result


def interval_price(value_fn: Callable[[float], float | None], t0: float, t1: float) -> float | None:
    """Time-weighted average of value_fn over [t0, t1], per quarter (each quarter at its own price)."""
    total = weight = 0.0
    a = t0
    while a < t1:
        b = min(t1, (a // Q + 1) * Q)
        v = value_fn((a + b) / 2)
        if v is not None:
            total += v * (b - a)
            weight += b - a
        a = b
    return total / weight if weight > 0 else value_fn((t0 + t1) / 2)


@dataclass
class SavingsLedger:
    """Actual savings per calendar day: {"2026-10-26": [eur, kwh_out]}."""

    days: dict[str, list[float]] = field(default_factory=dict)
    total: float = 0.0
    MAX_DAYS = 3660  # 10 years of daily totals

    def add(self, ts: float, eur: float, kwh: float, tz: tzinfo) -> None:
        day = datetime.fromtimestamp(ts, tz).date().isoformat()
        cur = self.days.setdefault(day, [0.0, 0.0])
        cur[0] += eur
        cur[1] += kwh
        self.total += eur
        if len(self.days) > self.MAX_DAYS:
            for old in sorted(self.days)[: len(self.days) - self.MAX_DAYS]:
                del self.days[old]

    def _sum(self, first: date, last: date) -> tuple[float, float, int]:
        eur = kwh = 0.0
        n = 0
        for day, (e, k) in self.days.items():
            d = date.fromisoformat(day)
            if first <= d <= last:
                eur += e
                kwh += k
                n += 1
        return round(eur, 2), round(kwh, 2), n

    def summary(self, now: float, tz: tzinfo) -> dict[str, Any]:
        today = datetime.fromtimestamp(now, tz).date()
        yday = today - timedelta(days=1)
        week_start = today - timedelta(days=today.weekday() + 7)  # Monday of last week
        month_last = today.replace(day=1) - timedelta(days=1)
        out = {}
        for key, first, last in (
            ("today", today, today),
            ("this_week", today - timedelta(days=today.weekday()), today),
            ("this_month", today.replace(day=1), today),
            ("yesterday", yday, yday),
            ("last_7_days", today - timedelta(days=7), yday),
            ("last_30_days", today - timedelta(days=30), yday),
            ("previous_week", week_start, week_start + timedelta(days=6)),
            ("previous_month", month_last.replace(day=1), month_last),
            ("this_year", today.replace(month=1, day=1), today),
            ("last_365_days", today - timedelta(days=365), yday),
            ("previous_year", date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)),
        ):
            eur, kwh, n = self._sum(first, last)
            out[key] = {"eur": eur, "kwh": kwh, "days_with_data": n, "from": first.isoformat(), "to": last.isoformat()}
        out["total"] = round(self.total, 2)
        out["first_day"] = min(self.days) if self.days else None
        return out


def charge_unit_cost(
    delta_kwh: float, hours: float, price: float | None, eff: float, pv_w: float | None, solar_cost: float
) -> float | None:
    """Cost per kWh in the battery for a SOC rise.

    Without a PV measurement everything counts as grid power (purchase price / efficiency).
    With a PV measurement the part of the charge power the PV delivers counts as solar energy.
    """
    if price is None:
        return None
    grid = price / eff
    if pv_w is None:
        return grid
    rate_w = delta_kwh / max(hours, 1 / 60) * 1000
    share = min(1.0, max(0.0, pv_w) / rate_w) if rate_w > 0 else 1.0
    return share * solar_cost + (1 - share) * grid


class StepSeries:
    """Time series with 'last value at or before t' lookup."""

    def __init__(self, points: list[tuple[float, float]]) -> None:
        points = sorted(points)
        self._t = [p[0] for p in points]
        self._v = [p[1] for p in points]

    def at(self, ts: float) -> float | None:
        i = bisect.bisect_right(self._t, ts) - 1
        return self._v[i] if i >= 0 else None


def price_value(raw: float) -> float:
    """Convert a price to EUR/kWh (Zonneplan units, cents or euros)."""
    if abs(raw) > 1000:
        return raw / 1e7
    if abs(raw) > 5:
        return raw / 100
    return raw


def reconstruct_cost(
    soc_points: list[tuple[float, float]],
    capacity: float,
    unit_cost_fn: Callable[[float, float, float], float | None],
    value_fn: Callable[[float], float | None] | None = None,
    ledger: SavingsLedger | None = None,
    tz: tzinfo | None = None,
    wear: float = 0.0,
) -> CostState:
    """Calculate the stored energy cost (and optionally the savings per day) from the SOC history."""
    st = CostState()
    for ts, soc in sorted(soc_points):
        saved = st.step(capacity * min(100.0, max(0.0, soc)) / 100, ts, unit_cost_fn, value_fn, wear)
        if saved and ledger is not None and tz is not None:
            ledger.add(ts, saved[0], saved[1], tz)
    st.source = "history" if st.avg is not None else "none"
    return st


# ---------------------------------------------------------------- planning
@dataclass
class Settings:
    """Settings for the planning."""

    efficiency: float = 0.85
    wear_ct: float = 5.0  # wear & discharge margin per kWh out of the battery
    charge_w: float = 3300
    discharge_w: float = 3500
    min_soc: float = 5
    max_soc: float = 100
    allow_export: bool = False
    profit_pct: float = 20.0  # minimum sell profit in % (0 = not used)
    profit_ct: float = 0.0  # minimum sell profit in ct/kWh (0 = not used); with both, the higher sell price
    sell_w: float = 3500  # power when selling at full power (Battery discharge settings)
    sell_on_value: bool = True  # sell price from the replacement value instead of the stored energy cost
    self_margin_ct: float = 10.0  # selling must beat using the energy in the house later by this much
    estimate_after: bool = True  # value leftover energy with prices estimated after the known prices
    reserve_enabled: bool = False  # emergency reserve: below reserve_price charge to at least reserve_soc
    reserve_price: float = 0.30  # EUR/kWh
    reserve_soc: float = 80.0  # %


@dataclass
class Slot:
    start: int
    price: float
    sell: float | None  # feed-in price offered to the optimiser (None = no export in the optimisation)
    hours: float
    max_in: float  # kWh added to the battery
    load: float  # kWh consumption
    quote: float | None = None  # feed-in price of this quarter (sell sensor, else purchase price)
    forecast: bool = False  # price not known yet: the last known price, continued (FORECAST_H)


FORECAST_H = 4  # hours after the last known price planned with that same price (estimate_after)
ESTIMATE_H = 12  # hours after the (forecast) prices that are estimated for the leftover-energy value


def estimate_after_horizon(prices: dict[int, float], end: int, hours: float = ESTIMATE_H) -> dict[int, float]:
    """Estimate prices for [end, end + hours): the same quarter 1 day earlier, else 2 days earlier."""
    out: dict[int, float] = {}
    for t in range(end, end + int(hours * 3600), Q):
        p = prices.get(t - 86400, prices.get(t - 2 * 86400))
        if p is not None:
            out[t] = p
    return out


_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def plan(
    now: float,
    prices: dict[int, float],
    capacity: float,
    soc: float,
    profile: Profile,
    profile_weekend: Profile | None,
    tz: tzinfo,
    s: Settings,
    avg_cost: float | None,
    sell_prices: dict[int, float] | None = None,
) -> dict[str, Any]:
    """Make the plan. Returns a dict with the results."""
    eff = min(1.0, max(0.5, s.efficiency))
    extra = s.wear_ct / 100
    e0 = capacity * min(100.0, max(0.0, soc)) / 100
    emin = min(capacity * s.min_soc / 100, e0)
    emax = max(capacity * s.max_soc / 100, e0)

    def local(ts: float) -> datetime:
        return datetime.fromtimestamp(ts, tz)

    def load_kw(ts: int) -> float:
        lt = local(ts)
        prof = profile_weekend if profile_weekend and lt.weekday() >= 5 else profile
        return profile_kw(prof, lt)

    # consecutive quarters from now (stops at the first gap)
    slots: list[Slot] = []
    t = q_start(now)
    while t in prices:
        hours = (t + Q - max(now, t)) / 3600
        slots.append(
            Slot(
                start=t,
                price=prices[t],
                # export is not optimised freely: it follows the discharge rule below (like the execution)
                sell=None,
                quote=sell_prices.get(t, prices[t]) if sell_prices else prices[t],
                hours=hours,
                max_in=s.charge_w / 1000 * hours * eff,
                load=min(load_kw(t), s.discharge_w / 1000) * hours,
            )
        )
        t += Q
    nk = len(slots)  # known quarters
    if nk == 0:
        raise ValueError("no price for the current quarter")
    # forecast: the last known price continues for FORECAST_H hours (planned like known quarters,
    # but never for selling); only reported as part of the chart series
    if s.estimate_after:
        last = slots[-1]
        for _ in range(int(FORECAST_H * 3600 / Q)):
            slots.append(Slot(start=t, price=last.price, sell=None, quote=last.quote, hours=Q / 3600,
                              max_in=s.charge_w / 1000 * Q / 3600 * eff,
                              load=min(load_kw(t), s.discharge_w / 1000) * Q / 3600, forecast=True))
            t += Q
    n = len(slots)

    cost = avg_cost if avg_cost is not None else min(sl.price / eff for sl in slots[:nk])
    # sell price: (base + wear) x (1 + profit %) and/or + profit ct; export only above it.
    # The stored energy cost is per kWh IN the battery and already includes the charge efficiency.
    markup = 1 + s.profit_pct / 100

    def sell_min(base: float) -> float:
        """Minimum sell price for a base (per kWh): + wear, then + profit % and/or + profit ct (higher one)."""
        b = base + extra
        options = ([b * markup] if s.profit_pct > 0 else []) + ([b + s.profit_ct / 100] if s.profit_ct > 0 else [])
        return max(options) if options else b

    keep = s.self_margin_ct / 100  # own use first: selling must beat later own use by this much

    # ---- grid of battery steps
    kmax = max(1, round(emax / STEP))
    kmin = min(int(np.ceil(emin / STEP - 1e-9)), kmax)
    k0 = min(kmax, max(0, round(e0 / STEP)))
    ks_all = np.arange(kmax + 1)

    # end value: the k-th kWh from the top = cheapest recharge (value decreasing towards full).
    # Recharging is possible in the remaining known quarters and, with estimate_after, in the
    # ESTIMATE_H hours after the known prices, estimated from the same quarter 1 (or 2) days earlier.
    # The estimates are only used for this valuation, never to plan charging.
    refill_slots = [(sl.price, sl.max_in) for sl in slots]
    estimated = estimate_after_horizon(prices, slots[-1].start + Q) if s.estimate_after else {}
    q_in = s.charge_w / 1000 * Q / 3600 * eff
    refill_slots += [(p, q_in) for p in estimated.values()]
    refill = sorted((p / eff, kwh) for p, kwh in refill_slots)
    unit_val = np.empty(kmax + 1)
    cum, idx = 0.0, 0
    for k in range(kmax, 0, -1):  # from full to empty
        pos = (kmax - k + 0.5) * STEP
        while idx < len(refill) - 1 and pos >= cum + refill[idx][1]:
            cum += refill[idx][1]
            idx += 1
        unit_val[k] = refill[idx][0]
    unit_val[0] = 0.0
    V = -np.cumsum(unit_val) * STEP  # V[k] = -(value in EUR of k steps of content)

    V_end = V
    INF = 1e18
    # the discharge price never needs to be above the highest price: the battery would not discharge
    # anyway. Keeps the chart and sensors readable when the emergency reserve makes the value very high.
    thr_cap = max(max(sl.price for sl in slots), max((sl.quote or 0) for sl in slots)) + extra + 0.01

    # ---- emergency reserve: when known quarters are below the reserve price, the battery must be at
    # least at reserve_soc after the last of them. The optimiser then charges in the cheapest of those
    # quarters. The target is capped to what charging in those quarters can reach from the minimum SOC,
    # so it never charges above the reserve price for it and discharging before the cheap quarters stays
    # possible (only charging is required). After that the battery is used as usual.
    reserve_at, reserve_k, reserve_pen = None, 0, None
    if s.reserve_enabled:
        cheap = [i for i in range(nk) if slots[i].price < s.reserve_price]
        if cheap:
            reserve_at = cheap[-1] + 1  # boundary after the last cheap quarter
            reachable = kmin + sum(int(slots[i].max_in / STEP + 1e-9) for i in cheap)
            reserve_k = min(kmax, round(capacity * min(100.0, s.reserve_soc) / 100 / STEP), reachable)
            reserve_pen = np.maximum(0, reserve_k - np.arange(kmax + 1)) * STEP * 5.0  # EUR 5 per kWh short

    def solve() -> tuple[list[int], list[int], list[float]]:
        """Dynamic programming over all slots: (path of battery steps, own-use steps per slot, thresholds)."""
        V = V_end
        if reserve_at == n:
            V = V + reserve_pen
        Vs = [None] * (n + 1)
        Vs[n] = V
        policy = [None] * n
        load_steps_of = [0] * n
        for i in range(n - 1, -1, -1):
            sl = slots[i]
            max_up = int(sl.max_in / STEP + 1e-9)
            max_out = s.discharge_w / 1000 * sl.hours
            load_steps = int(min(sl.load, max_out) / STEP + 1e-9)
            if sl.load > EPS:
                load_steps = max(1, load_steps)
            load_steps_of[i] = load_steps
            # no floor on the stored energy cost: what was paid is sunk; the value of the energy is
            # what it would cost to recharge it later (the optimisation already accounts for that)
            sell_ok = sl.sell is not None
            if sell_ok:  # selling: the battery delivers the sell power (or the house load if higher)
                # the execution discharges at the sell power (also above the planning discharge power)
                sell_out = max(sl.load, s.sell_w / 1000 * sl.hours)
                out_steps = max(load_steps, int(sell_out / STEP + 1e-9))
            else:
                out_steps = load_steps
            # yield per discharge step: own consumption first (purchase price), then export
            gains = [sl.price - extra if u < load_steps else sl.sell - extra - keep for u in range(out_steps)]
            gain_cum = np.concatenate(([0.0], np.cumsum(gains) * STEP))
            charge_step = STEP / eff * sl.price + 1e-7  # tiny extra: do not charge at equal cost

            best = V.copy()
            pol = np.zeros(kmax + 1, dtype=np.int16)
            for d in range(1, max_up + 1):
                if d > kmax:
                    break
                cand = np.full(kmax + 1, INF)
                cand[: kmax + 1 - d] = d * charge_step + V[d:]
                better = cand < best - 1e-12
                best[better] = cand[better]
                pol[better] = d
            for d in range(1, len(gain_cum)):
                if kmin + d > kmax:
                    break
                cand = np.full(kmax + 1, INF)
                cand[kmin + d:] = -gain_cum[d] + V[kmin: kmax + 1 - d]
                better = cand < best - 1e-12
                best[better] = cand[better]
                pol[better] = -d
            V = best
            if reserve_at == i:
                V = V + reserve_pen
            Vs[i] = V
            policy[i] = pol
        path = [k0]
        k = k0
        for i in range(n):
            k = int(k + policy[i][k])
            path.append(k)
        # discharge threshold: value of the next kWh on the planned path + wear + margin
        thr: list[float] = []
        for i in range(n):
            kk = path[i + 1] + 1 if path[i + 1] < path[i] else path[i + 1]
            kk = max(kmin + 1, min(kmax, kk))
            thr.append(min(float(Vs[i + 1][kk - 1] - Vs[i + 1][kk]) / STEP + extra, thr_cap))
        return path, load_steps_of, thr

    def flows(path: list[int]) -> tuple[list[float], list[float], list[float]]:
        """kWh into the battery, out of the battery and exported per slot, for a path."""
        c_in, d_out, export = [0.0] * n, [0.0] * n, [0.0] * n
        for i in range(n):
            d = path[i + 1] - path[i]
            if d > 0:
                c_in[i] = d * STEP
            elif d < 0:
                d_out[i] = -d * STEP
                if slots[i].sell is not None and -d > load_steps_of[i]:
                    export[i] = max(0.0, d_out[i] - slots[i].load)
        return c_in, d_out, export

    # ---- pass 1, without selling: the value of the energy in the battery now
    path, load_steps_of, thresholds = solve()
    # sell price = (base + wear) x (1 + profit %) and/or + profit ct: the minimum profit on the purchase.
    # Base for the energy in the battery now: its value (what recharging it later costs) or the stored
    # energy cost; energy charged later is added at charge price / efficiency (average, like the
    # stored energy cost), so charging to sell is only planned when the sale makes the minimum profit.
    stock_base = thresholds[0] - extra if s.sell_on_value else cost
    sell_base = stock_base + extra  # base + wear, before the profit
    # ---- pass 2..: selling allowed in known quarters; the optimiser picks the quarters that pay most and
    # sells a kWh only when feed-in price - wear - own-use margin beats using it in the house later.
    # Every planned sale is then checked against the average purchase of the battery content at that
    # moment; quarters below the minimum profit are excluded and the plan is made again.
    sell_thr = [sell_min(stock_base)] * n
    if s.allow_export:
        floor = sell_min(min([stock_base] + [sl.price / eff for sl in slots[:nk]]))
        banned: set[int] = set()
        for attempt in range(12):
            for i, sl in enumerate(slots):
                sl.sell = (sl.quote if not sl.forecast and sl.quote is not None and sl.quote > floor
                           and i not in banned else None)
            path, load_steps_of, thresholds = solve()
            c_in, d_out, export = flows(path)
            kwh, base = e0, stock_base
            bad = set()
            for i, sl in enumerate(slots):
                if c_in[i] > 0:
                    base = (base * kwh + sl.price / eff * c_in[i]) / (kwh + c_in[i]) if kwh + c_in[i] > EPS else sl.price / eff
                sell_thr[i] = sell_min(base)
                if export[i] > 0.001 and sl.quote < sell_thr[i] - 1e-9:
                    bad.add(i)
                kwh = max(0.0, kwh + c_in[i] - d_out[i])
            if not bad:
                break
            banned |= bad
            if attempt == 11:  # last resort: no selling at all rather than a sale below the minimum
                for sl in slots:
                    sl.sell = None
                path, load_steps_of, thresholds = solve()

    c_in, d_out, export = flows(path)  # kWh into / out of the battery, of which exported

    sell_price = sell_thr[0]
    level = [e0] + [0.0] * n
    for i in range(n):
        level[i + 1] = level[i] + c_in[i] - d_out[i]
    level = [min(emax, max(0.0, lv)) for lv in level]

    # ---- now
    cur = slots[0]
    if c_in[0] > 0.001:
        mode = "charge"
    elif d_out[0] > 0.001:
        mode = "discharge"
    else:
        mode = "idle"
    charge_w = round(min(s.charge_w, c_in[0] / eff / cur.hours * 1000)) if mode == "charge" else 0
    max_w = max(s.discharge_w, s.sell_w) if export[0] > 0.001 else s.discharge_w
    discharge_w = round(min(max_w, d_out[0] / cur.hours * 1000)) if mode == "discharge" else 0

    # past quarters (only for the chart)
    past: list[int] = []
    t = q_start(now) - Q
    while t in prices and len(past) < HISTORY_QUARTERS:
        past.append(t)
        t -= Q
    past.reverse()

    # ---- summary
    today = local(now).date()

    def fmt(ts: float) -> str:
        return local(ts).strftime("%H:%M")

    def fmt_at(ts: float) -> str:
        lt = local(ts)
        return ("" if lt.date() == today else _DAYS[lt.weekday()] + " ") + fmt(ts)

    def act(i: int) -> str:
        if c_in[i] > 0.001:
            return "C"
        if export[i] > 0.001:
            return "S"
        if d_out[i] > 0.001:
            return "D"
        return "-"

    acts = [act(i) for i in range(n)]
    # the chart series covers the forecast quarters too; everything else only the known prices
    series_slots, series_acts = slots, acts
    series_soc = [round(lv / capacity * 1000) / 10 for lv in level]
    forecast_q = n - nk
    forecast_price = slots[-1].price if forecast_q else None
    n = nk
    slots, acts = slots[:n], acts[:n]
    c_in, d_out, export, level = c_in[:n], d_out[:n], export[:n], level[: n + 1]

    def ranges(codes: str) -> list[tuple[int, int]]:
        out: list[list[int]] = []
        for i, sl in enumerate(slots):
            if acts[i] not in codes:
                continue
            if out and out[-1][1] == sl.start:
                out[-1][1] = sl.start + Q
            else:
                out.append([sl.start, sl.start + Q])
        return [(a, b) for a, b in out]

    def ranges_where(pred) -> list[tuple[int, int]]:
        out: list[list[int]] = []
        for i, sl in enumerate(slots):
            if not pred(i):
                continue
            if out and out[-1][1] == sl.start:
                out[-1][1] = sl.start + Q
            else:
                out.append([sl.start, sl.start + Q])
        return [(a, b) for a, b in out]

    def fmt_range(r: tuple[int, int]) -> str:
        return f"{fmt_at(r[0])}-{fmt(r[1])}"

    def slot_ts(i: int) -> float:
        return max(now, slots[i].start) if i < n else slots[-1].start + Q

    charge_r, discharge_r, sell_r = ranges("C"), ranges("DS"), ranges("S")
    charge_q = sum(1 for a in acts if a == "C")
    grid_in = sum(c / eff for c in c_in)
    grid_cost = sum(c / eff * sl.price for c, sl in zip(c_in, slots))
    charge_hours = sum(sl.hours for a, sl in zip(acts, slots) if a == "C")
    avg_charge_w = round(grid_in / charge_hours * 1000) if charge_hours > EPS else 0
    out_kwh = sum(d_out)
    export_kwh = sum(export)
    self_kwh = out_kwh - export_kwh
    avoided = sum((d - e) * sl.price for d, e, sl in zip(d_out, export, slots))
    export_rev = sum(e * (sl.quote or 0) for e, sl in zip(export, slots))
    revenue = avoided + export_rev
    load_total = sum(sl.load for sl in slots)
    # expected savings until the end of the horizon: revenue (avoided purchase +
    # export) - charging cost, corrected for more/less content at the end
    stock_delta = level[n] - e0
    expected_savings = revenue - grid_cost + stock_delta * cost
    expected_wear = out_kwh * s.wear_ct / 100
    soc_fc = [round(lv / capacity * 1000) / 10 for lv in level]
    soc_min_i = min(range(n + 1), key=lambda i: level[i])
    end_ts = slots[-1].start + Q
    discharge_price = round(thresholds[0], 4)
    value_now = thresholds[0] - extra

    cycles, prev = 0, ""
    for a in acts:
        m = "c" if a == "C" else "d" if a in "DS" else ""
        if m and m != prev:
            cycles += m == "d"
            prev = m
    full_i = next((i for i in range(1, n + 1) if acts[i - 1] == "C" and level[i] >= emax - 0.1), None)

    mode_name = {"C": "charge", "D": "discharge", "S": "export", "-": "grid"}
    soc_steps = []
    for i in range(n):
        if i == 0 or acts[i] != acts[i - 1]:
            soc_steps.append({"time": local(slot_ts(i)).isoformat(), "label": fmt_at(slot_ts(i)),
                              "soc": soc_fc[i], "mode": mode_name[acts[i]]})
    soc_steps.append({"time": local(end_ts).isoformat(), "label": fmt_at(end_ts), "soc": soc_fc[n], "mode": "end"})

    mode_txt = {"charge": f"charging {charge_w} W", "discharge": "discharging", "idle": "idle"}[mode]
    est = " (estimated)" if avg_cost is None else ""
    report: list[dict[str, Any]] = [
        {"icon": "🔋", "title": f"Battery: {capacity:.1f} kWh (SOC now {soc:.0f}%, max {s.max_soc:g}%)"},
        {"icon": "📅", "title": f"Planning until {fmt_at(end_ts)}",
         **({"sub": f"then {forecast_q // 4} h forecast at the last known price €{forecast_price:.3f}"}
            if forecast_q else {})},
        {"icon": "▶️", "title": f"Now: {mode_txt} (price €{cur.price:.3f})"},
        {"icon": "🏷️", "title": f"Stored energy cost: €{cost:.3f}/kWh ({e0:.1f} kWh){est}"},
        {"icon": "♻️", "title": f"Stored energy value: €{value_now:.3f}/kWh",
         "sub": (f"cost of recharging later; after {local(series_slots[-1].start + Q).strftime('%a %H:%M')} estimated "
                 f"from the day before (lowest €{min(estimated.values()):.3f})") if estimated else
                "cost of recharging later within the known prices"},
    ]
    reserve_info = None
    if s.reserve_enabled:
        if reserve_at is not None:
            goal = round(reserve_k * STEP / capacity * 100)
            reached = soc_fc[reserve_at]
            by = fmt_at(slot_ts(reserve_at))
            reserve_info = {"active": True, "target_soc": goal, "by": local(slot_ts(reserve_at)).isoformat(),
                            "reached_soc": reached}
            report.append({
                "icon": "🛟", "kind": "reserve",
                "title": f"Emergency reserve: at least {goal}% by {by} (prices below €{s.reserve_price:.2f})",
                "sub": f"charging in the cheapest quarters below €{s.reserve_price:.2f}; expected {reached:.0f}% at {by}"
                       + (f" (at most {goal}% can be reached below €{s.reserve_price:.2f}, set {s.reserve_soc:g}%)"
                          if goal < s.reserve_soc - 0.5 else "")
                       + ". After that the battery is used as usual",
            })
        else:
            reserve_info = {"active": False}
            report.append({"icon": "🛟", "kind": "reserve",
                           "title": f"Emergency reserve ({s.reserve_soc:g}%): no prices below €{s.reserve_price:.2f} "
                                    "in the known prices"})
    if charge_r:
        report.append({
            "icon": "⬇️", "kind": "charge",
            "title": f"Charging ({charge_q} quarters" + (f", {cycles} cycles" if cycles > 1 else "") + f", avg. {avg_charge_w} W)",
            "items": [fmt_range(r) for r in charge_r],
            "sub": f"{sum(c_in):.1f} kWh planned, avg. €{grid_cost / grid_in:.3f}/kWh"
                   + (f", full at {fmt_at(slot_ts(full_i))}" if full_i else ""),
        })
    else:
        report.append({"icon": "⬇️", "kind": "charge", "title": "Charging: not needed within the horizon"})
    if discharge_r:
        sub = f"{out_kwh:.1f} kWh"
        if self_kwh > 0.01:
            sub += f", avg. €{avoided / self_kwh:.3f}/kWh, avoided purchase €{avoided:.2f}"
        if export_kwh > 0.01:
            sub += f"; {export_kwh:.1f} kWh exported, revenue €{export_rev:.2f}"
        report.append({
            "icon": "🔴", "kind": "discharge",
            "title": "Discharging",
            "items": [fmt_range(r) for r in discharge_r],
            "sub": sub,
        })
    else:
        report.append({"icon": "🔴", "kind": "discharge", "title": "Discharging: no quarters above the discharge price"})
    # selling: planned export, or (selling off) the quarters above the sell price
    sell_ref = [sl.quote for sl in slots]
    sell_lbl = f"the sell price (now €{sell_price:.3f})" if s.sell_on_value else f"€{sell_price:.3f}"
    if s.allow_export:
        if sell_r:
            report.append({
                "icon": "💰", "kind": "sell",
                "title": f"Selling in the best quarters (export > {sell_lbl})",
                "items": [fmt_range(r) for r in sell_r],
                "sub": f"{export_kwh:.1f} kWh, avg. €{export_rev / export_kwh:.3f}/kWh, revenue €{export_rev:.2f}",
            })
        else:
            report.append({"icon": "💰", "kind": "sell",
                           "title": f"Selling: no quarters above {sell_lbl}"})
    else:
        above = [i for i in range(n) if sell_ref[i] is not None and sell_ref[i] >= sell_thr[i]]
        if above:
            top = max(above, key=lambda i: sell_ref[i])
            report.append({
                "icon": "💰", "kind": "sell",
                "title": f"Sell above {sell_lbl} (selling is off)",
                "items": [fmt_range(r) for r in ranges_where(lambda i: i in set(above))],
                "sub": f"{len(above)} quarters, highest €{sell_ref[top]:.3f} at {fmt_at(slot_ts(top))}",
            })
        else:
            best = max(range(n), key=lambda i: sell_ref[i] if sell_ref[i] is not None else -1e9)
            report.append({
                "icon": "💰", "kind": "sell",
                "title": f"Selling: no quarters above {sell_lbl}",
                "sub": f"highest price €{sell_ref[best]:.3f} at {fmt_at(slot_ts(best))}",
            })
    report.append({
        "icon": "💵", "kind": "savings",
        "title": f"Expected savings: €{expected_savings:.2f} (until {fmt_at(end_ts)})",
        "sub": f"revenue €{revenue:.2f} − charging cost €{grid_cost:.2f}"
               + (f" {'+' if stock_delta >= 0 else '−'} {abs(stock_delta):.1f} kWh stored × €{cost:.3f}"
                  if abs(stock_delta) > 0.05 else "")
               + f"; after wear €{expected_savings - expected_wear:.2f}",
    })
    report.append({
        "icon": "📈", "kind": "soc",
        "title": f"Expected battery (consumption {load_total:.1f} kWh, of which {self_kwh:.1f} kWh from the battery)",
        "sub": f"Lowest: {soc_fc[soc_min_i]:.0f}% at {fmt_at(slot_ts(soc_min_i))}",
    })
    report.append({
        "icon": "💶", "title": f"Discharge price now: €{discharge_price:.3f}/kWh",
        "sub": f"€{value_now:.3f} value + {s.wear_ct:g} ct wear cost & discharge margin",
    })
    base_txt = (f"€{sell_base - extra:.3f} stored energy value (cost of recharging later)" if s.sell_on_value
                else f"€{cost:.3f} stored energy cost incl. {eff * 100:.0f}% efficiency")
    pct_txt = f"× {markup:.2f} (profit {s.profit_pct:g}%)"
    ct_txt = f"+ {s.profit_ct:g} ct profit"
    if s.profit_pct > 0 and s.profit_ct > 0:
        how = f"{pct_txt} or {ct_txt}, whichever is higher"
    elif s.profit_pct > 0:
        how = pct_txt
    elif s.profit_ct > 0:
        how = ct_txt
    else:
        how = "no minimum profit (profit % and profit ct are both 0)"
    report.append({
        "icon": "💰", "title": f"Sell price: €{sell_price:.3f}/kWh",
        "sub": f"({base_txt} + {s.wear_ct:g} ct wear cost & discharge margin) {how}. "
               + ("Below this price the battery never sells; above it, it sells at full power in the best-paying "
                  f"quarters, only when that beats using the energy in the house later by {s.self_margin_ct:g} ct. "
                  "Energy charged to sell counts at charge price ÷ efficiency in the average purchase, so charging "
                  "at a high price to sell at a higher one is planned when the sale still makes the minimum profit. "
                  "Set with Minimum sell profit (% or ct; 0 = not used) and Own use before selling"
                  if s.allow_export else "Selling is off"),
    })

    # plain text (same content)
    lines: list[str] = []
    for r in report:
        lines.append(f"{r['icon']} {r['title']}")
        if r.get("items"):
            lines.append(", ".join(r["items"]))
        if r.get("kind") == "soc":
            lines += [f"{st['label']} {st['soc']:.0f}% {st['mode']}" for st in soc_steps[:12]]
            if len(soc_steps) > 12:
                lines.append(f"… {soc_steps[-1]['label']} {soc_steps[-1]['soc']:.0f}% (end)")
        if r.get("sub"):
            lines.append(f"({r['sub']})")

    def iso(ts: float) -> str:
        return local(ts).isoformat()

    def next_action() -> str:
        if mode != "idle":
            return mode
        nxt = next((i for i in range(n) if acts[i] != "-"), None)
        if nxt is None:
            return "idle"
        return f"{mode_name[acts[nxt]]} at {fmt_at(slots[nxt].start)}"

    return {
        "mode": mode,
        "next_action": next_action(),
        "charge_power": charge_w,
        "discharge_power": discharge_w,
        "sell_now": mode == "discharge" and acts[0] == "S",  # this quarter is one of the planned sell quarters
        "price_now": cur.price,
        "sell_price_now": cur.quote,
        "discharge_price": discharge_price,
        "energy_value": round(value_now, 4),
        "sell_price": round(sell_price, 4),
        "sell_base": round(sell_base, 4),
        "sell_on_value": s.sell_on_value,
        "profit_pct": s.profit_pct,
        "profit_ct": s.profit_ct,
        "reserve": reserve_info,
        "allow_export": s.allow_export,
        "cost": round(cost, 4),
        "stored_kwh": round(e0, 3),
        "soc_end": soc_fc[-1],
        "soc_min": soc_fc[soc_min_i],
        "prices_known_until": iso(end_ts),
        "planned_grid_charge_kwh": round(grid_in, 3),
        "planned_charge_cost": round(grid_cost, 2),
        "planned_discharge_kwh": round(out_kwh, 3),
        "planned_export_kwh": round(export_kwh, 3),
        "planned_revenue": round(revenue, 2),
        "expected_savings": round(expected_savings, 2),
        "expected_savings_after_wear": round(expected_savings - expected_wear, 2),
        "charge_ranges": [{"start": iso(a), "end": iso(b)} for a, b in charge_r],
        "discharge_ranges": [{"start": iso(a), "end": iso(b)} for a, b in discharge_r],
        "report": report,
        "soc_steps": soc_steps,
        "text": "\n".join(lines),
        # Per quarter from 'start'; the first 'now' quarters are the past (price only).
        "series": {
            "start": iso(past[0] if past else slots[0].start),
            "now": len(past),
            "plan": "." * len(past) + "".join(series_acts),  # C charge, D discharge, S export, - idle
            "price": [round(prices[t], 4) for t in past] + [round(sl.price, 4) for sl in series_slots],
            "threshold": [None] * len(past) + [round(t, 4) for t in thresholds],
            "sell": [None] * len(past) + [round(t, 4) for t in sell_thr],
            "soc": [None] * len(past) + series_soc,
            "forecast": forecast_q,  # the last 'forecast' quarters are the last known price, continued
        },
    }
