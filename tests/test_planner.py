"""Planner tests: pure Python (numpy + pyyaml), no Home Assistant needed."""

from datetime import datetime
import importlib.util
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

import pytest
import yaml

_PATH = Path(__file__).parent.parent / "custom_components" / "accu_planner" / "planner.py"
_spec = importlib.util.spec_from_file_location("accu_planner_planner", _PATH)
P = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = P
_spec.loader.exec_module(P)

TZ = ZoneInfo("Europe/Amsterdam")
PROFILE = P.parse_profile("07-10=1.5; 17-19=2.5; 19-22=1.5; 22-07=1.0; *=0.4")[0]


@pytest.fixture(scope="module")
def prices():
    attrs = yaml.safe_load((Path(__file__).parent / "prices_2026_11_03.yaml").read_text())
    return P.read_prices(attrs, TZ)


def _settings(**kw):
    base = dict(efficiency=0.85, wear_ct=3, charge_w=3300, discharge_w=3500, min_soc=5, max_soc=100,
                allow_export=True, profit_pct=75)
    base.update(kw)
    return P.Settings(**base)


def _plan(prices, soc=99, **kw):
    now = datetime(2026, 11, 3, 13, 51, tzinfo=TZ).timestamp()
    return P.plan(now, prices, 21.4, soc, PROFILE, None, TZ, _settings(**kw), 0.464)


def test_read_prices(prices):
    assert len(prices) == 192
    first = datetime(2026, 11, 3, 0, 0, tzinfo=TZ).timestamp()
    assert prices[int(first)] == pytest.approx(0.40)


def test_parse_profile():
    prof, bad = P.parse_profile("07-10=1.5; 17:30-19=2.5; *=0.4")
    assert not bad
    assert P.profile_kw(prof, datetime(2026, 11, 3, 8, 0, tzinfo=TZ)) == 1.5
    assert P.profile_kw(prof, datetime(2026, 11, 3, 18, 0, tzinfo=TZ)) == 2.5
    assert P.profile_kw(prof, datetime(2026, 11, 3, 12, 0, tzinfo=TZ)) == 0.4
    assert P.parse_profile("nonsense")[1]


def test_discharge_price_is_replacement_value(prices):
    """Discharge price = cost of recharging later (0.37 / 0.85) + wear, not the stored cost (0.464)."""
    r = _plan(prices)
    assert r["energy_value"] == pytest.approx(0.435, abs=0.002)
    assert r["discharge_price"] == pytest.approx(0.465, abs=0.002)
    # discharging at 0.48 pays off because recharging at <= 0.37 is possible tomorrow
    assert r["discharge_ranges"][0]["start"] == "2026-11-03T15:45:00+01:00"


def test_charges_only_the_cheapest_quarters(prices):
    r = _plan(prices)
    assert 0 < r["planned_grid_charge_kwh"] < 6
    for rng in r["charge_ranges"]:
        assert rng["start"].startswith("2026-11-04")


def test_sell_price_modes(prices):
    on = _plan(prices, sell_on_value=True)
    off = _plan(prices, sell_on_value=False)
    assert off["sell_price"] == pytest.approx((0.464 + 0.03) * 1.75, abs=0.001)
    assert on["sell_price"] == pytest.approx(on["discharge_price"] * 1.75, abs=0.001)
    low = _plan(prices, sell_on_value=True, profit_pct=10, self_margin_ct=0)
    assert "S" in low["series"]["plan"]


def test_no_export_when_not_allowed(prices):
    r = _plan(prices, allow_export=False, profit_pct=0)
    assert "S" not in r["series"]["plan"]


def test_savings_split_over_quarters():
    st = P.CostState(avg=0.30, kwh=10, t=600)
    quarter_prices = {0: 0.40, 900: 0.50}
    saved = st.step(9, 1200, lambda d, h, t: 0.4, lambda ts: quarter_prices.get(int(ts // 900 * 900)))
    assert saved == (pytest.approx(0.15), 1)


def test_savings_ledger_periods():
    led = P.SavingsLedger()
    now = datetime(2026, 11, 3, 12, 0, tzinfo=TZ).timestamp()
    led.add(now, 1.0, 2.0, TZ)
    led.add(now - 86400, 0.5, 1.0, TZ)
    s = led.summary(now, TZ)
    assert s["today"]["eur"] == 1.0
    assert s["yesterday"]["eur"] == 0.5
    assert s["total"] == 1.5


def test_estimate_after_known_prices():
    """Only today's prices known, cheap night behind us: with the estimate the battery is used at ~0.40."""
    from datetime import timedelta

    day = datetime(2026, 11, 16, 0, 0, tzinfo=TZ)
    prices = {}
    for i in range(96):
        h = i / 4
        p = min(0.40, 0.26 + 0.02 * abs(h - 4)) if h < 7 else (0.46 if 17.5 <= h < 20 else 0.40)
        prices[int((day + timedelta(minutes=15 * i)).timestamp())] = round(p, 3)
    now = datetime(2026, 11, 16, 8, 11, tzinfo=TZ).timestamp()

    def run(est):
        return P.plan(now, prices, 21.5, 100, PROFILE, None, TZ, _settings(estimate_after=est), 0.313)

    off, on = run(False), run(True)
    assert off["discharge_price"] > 0.46  # only the known (expensive) quarters to refill: battery stays full
    assert not off["discharge_ranges"]
    assert on["discharge_price"] == pytest.approx(0.40, abs=0.005)
    assert on["discharge_ranges"]
    assert on["planned_grid_charge_kwh"] == 0  # estimates are never used to plan charging


def _two_peaks():
    """Wed 12:00 .. Thu 23:45: Thu morning peak ~1.15, evening peak 1.26 at 18:30 (like 2 Dec 2026)."""
    from datetime import timedelta

    pts = {12: 0.40, 15: 0.44, 16: 0.50, 20: 0.50, 22: 0.45, 30: 0.45, 31: 0.55, 32: 0.95, 33: 1.15, 34: 1.0,
           36: 0.85, 38: 0.80, 40: 0.88, 41: 1.1, 42: 1.2, 42.5: 1.26, 43: 1.2, 44: 1.0, 45: 0.75, 46: 0.6, 47.75: 0.52}
    ks = sorted(pts)

    def price(h):
        for a, b in zip(ks, ks[1:]):
            if a <= h <= b:
                return pts[a] + (pts[b] - pts[a]) * (h - a) / (b - a)
        return pts[ks[-1]]

    day = datetime(2026, 12, 2, 0, 0, tzinfo=TZ)
    return {int((day + timedelta(minutes=15 * i)).timestamp()): round(price(i / 4), 3) for i in range(48, 192)}


def _plan_peaks(**kw):
    now = datetime(2026, 12, 2, 15, 16, tzinfo=TZ).timestamp()
    return P.plan(now, _two_peaks(), 10.0, 99, PROFILE, None, TZ, _settings(wear_ct=5, **kw), 0.404)


def _sold_prices(r):
    s = r["series"]
    return [p for a, p in zip(s["plan"], s["price"]) if a == "S"]


def test_sells_in_the_best_quarters_not_the_first():
    """Reaching the sell price does not mean selling: only the best-paying quarters (evening peak)."""
    r = _plan_peaks(profit_pct=20)
    sold = _sold_prices(r)
    assert sold
    assert min(sold) >= 1.1  # only the top of the peaks, not the first quarters above the sell price (0.70)
    assert r["planned_export_kwh"] > 0
    # the battery is not emptied before the evening peak is over
    assert r["discharge_ranges"][-1]["end"] >= "2026-12-03T20:00"


def test_profit_pct_is_only_the_minimum():
    """20 % / 40 %: the evening peak is above the sell price, so it sells there (best quarters only)."""
    for pct in (20, 40):
        r = _plan_peaks(profit_pct=pct)
        assert r["sell_price"] < 1.2
        sold = _sold_prices(r)
        assert sold, pct
        assert min(sold) >= r["sell_price"]
    # far above every price: never sell
    assert not _sold_prices(_plan_peaks(profit_pct=300))


def test_own_use_before_selling():
    """Selling at ~1.2 while the house would later buy at ~1.1: a high own-use margin keeps it for the house."""
    low, high = _plan_peaks(profit_pct=20, self_margin_ct=0), _plan_peaks(profit_pct=20, self_margin_ct=30)
    assert low["planned_export_kwh"] > high["planned_export_kwh"]
    assert not _sold_prices(high)
    assert high["planned_discharge_kwh"] > 8  # all used in the house in the expensive quarters


def test_forecast_continues_the_last_price():
    r = _plan_peaks(profit_pct=20)
    s = r["series"]
    assert s["forecast"] == 16
    assert s["price"][-16:] == [s["price"][-17]] * 16
    assert "S" not in s["plan"][-16:]  # never sell on a forecast
    assert r["prices_known_until"] == "2026-12-04T00:00:00+01:00"  # report covers the known prices only
    assert _plan_peaks(profit_pct=20, estimate_after=False)["series"]["forecast"] == 0


def test_sell_now_flag():
    now = datetime(2026, 12, 3, 18, 20, tzinfo=TZ).timestamp()
    r = P.plan(now, _two_peaks(), 10.0, 80, PROFILE, None, TZ, _settings(wear_ct=5, profit_pct=20), 0.404)
    assert r["sell_now"] is True
    assert r["discharge_power"] > 0
    assert _plan_peaks(profit_pct=20)["sell_now"] is False


def test_sell_profit_as_amount_or_percentage(prices):
    """Profit as %, as ct, or both (higher sell price); 0 = not used."""
    base = 0.464 + 0.03  # stored energy cost + wear (sell_on_value off)
    pct = _plan(prices, sell_on_value=False, profit_pct=20, profit_ct=0)
    ct = _plan(prices, sell_on_value=False, profit_pct=0, profit_ct=15)
    both = _plan(prices, sell_on_value=False, profit_pct=20, profit_ct=15)
    none = _plan(prices, sell_on_value=False, profit_pct=0, profit_ct=0)
    assert pct["sell_price"] == pytest.approx(base * 1.2, abs=0.001)
    assert ct["sell_price"] == pytest.approx(base + 0.15, abs=0.001)
    assert both["sell_price"] == pytest.approx(max(base * 1.2, base + 0.15), abs=0.001)
    assert none["sell_price"] == pytest.approx(base, abs=0.001)
    assert "+ 15 ct profit" in ct["text"] and "whichever is higher" in both["text"]


def _expensive_day(**kw):
    """Battery nearly empty; 0.80 until 17:00, 1.30 from 17:00 to 20:00, then 0.70."""
    from datetime import timedelta

    day = datetime(2026, 12, 2, 0, 0, tzinfo=TZ)
    prices = {int((day + timedelta(minutes=15 * i)).timestamp()): (0.80 if i < 68 else 1.30 if i < 80 else 0.70) for i in range(40, 96)}
    now = datetime(2026, 12, 2, 10, 5, tzinfo=TZ).timestamp()
    s = _settings(wear_ct=5, profit_pct=0, min_soc=5, **kw)
    return P.plan(now, prices, 10.0, 5, PROFILE, None, TZ, s, 0.40)


def test_charges_to_sell_when_the_margin_is_made():
    """Charging at 0.80 (0.94 in the battery) to sell at 1.30: 1.30 >= 0.94 + 0.05 wear + 30 ct."""
    r = _expensive_day(profit_ct=30)
    assert r["planned_grid_charge_kwh"] > 5
    assert r["planned_export_kwh"] > 0


def test_no_charging_to_sell_below_the_margin():
    """With 40 ct the same trade is not enough (needs 1.39): charge only for the house, sell nothing."""
    r = _expensive_day(profit_ct=40)
    assert r["planned_export_kwh"] == 0
    assert r["planned_grid_charge_kwh"] > 0  # still worth charging for own use at 1.30 (17-20)


def test_sells_at_the_sell_power_not_the_planning_discharge_power():
    """Planning discharge power 2500 W, sell power 3500 W: a sell quarter uses the sell power."""
    now = datetime(2026, 12, 3, 18, 1, tzinfo=TZ).timestamp()
    s = _settings(wear_ct=5, profit_pct=20, discharge_w=2500, sell_w=3500)
    r = P.plan(now, _two_peaks(), 10.0, 80, PROFILE, None, TZ, s, 0.404)
    assert r["sell_now"] is True
    assert r["discharge_power"] > 3000


def test_savings_subtract_wear():
    """1 kWh delivered at 0.50 with a stored energy cost of 0.30 and 5 ct wear saves 0.15."""
    st = P.CostState(avg=0.30, kwh=10, t=0)
    saved = st.step(9, 900, lambda d, h, t: 0.4, lambda ts: 0.50, 0.05)
    assert saved == (pytest.approx(0.15), 1)


def test_savings_ledger_years():
    led = P.SavingsLedger()
    now = datetime(2026, 12, 3, 12, 0, tzinfo=TZ).timestamp()
    led.add(now, 2.0, 4.0, TZ)
    led.add(datetime(2026, 1, 5, 12, 0, tzinfo=TZ).timestamp(), 1.0, 2.0, TZ)
    led.add(datetime(2025, 6, 1, 12, 0, tzinfo=TZ).timestamp(), 0.5, 1.0, TZ)
    s = led.summary(now, TZ)
    assert s["this_year"]["eur"] == 3.0
    assert s["previous_year"]["eur"] == 0.5
    assert s["last_365_days"]["eur"] == 1.0  # 5 Jan 2026 is within, today and June 2025 are not
    assert s["total"] == 3.5


def _cheap_night(**kw):
    """00:00-06:00 at 0.29, except 02:00-04:00 at 0.25; then 0.32 all day. Battery at 20 %."""
    from datetime import timedelta

    day = datetime(2026, 12, 15, 0, 0, tzinfo=TZ)

    def price(i):
        return 0.25 if 8 <= i < 16 else 0.29 if i < 24 else 0.32

    prices = {int((day + timedelta(minutes=15 * i)).timestamp()): price(i) for i in range(96)}
    now = datetime(2026, 12, 15, 0, 1, tzinfo=TZ).timestamp()
    return P.plan(now, prices, 21.4, 20, PROFILE, None, TZ, _settings(wear_ct=5, **kw), 0.40)


def test_no_reserve_charges_less():
    r = _cheap_night(reserve_enabled=False)
    s = r["series"]
    assert s["soc"][s["now"] + 24] < 50  # without the reserve it only charges what pays off
    assert r["reserve"] is None


def test_reserve_charges_to_80_in_the_cheapest_quarters():
    r = _cheap_night(reserve_enabled=True, reserve_price=0.30, reserve_soc=80)
    s = r["series"]
    soc_at_6 = s["soc"][s["now"] + 24]  # 06:00, end of the cheap night
    assert soc_at_6 >= 79.5
    assert r["reserve"]["active"] and r["reserve"]["target_soc"] == 80
    # charged in the cheapest quarters (0.25 at 02:00-04:00) first
    charged = [p for a, p in zip(s["plan"], s["price"]) if a == "C"]
    assert charged.count(0.25) == 8
    assert all(p < 0.30 for p in charged)  # never above the reserve price


def test_reserve_below_price_not_reached():
    """No prices below 0.20: the reserve does nothing, the plan is the same as without it."""
    r = _cheap_night(reserve_enabled=True, reserve_price=0.20)
    assert r["reserve"] == {"active": False}
    assert r["series"]["plan"] == _cheap_night(reserve_enabled=False)["series"]["plan"]


def test_reserve_does_not_blow_up_the_discharge_price():
    """One cheap quarter at 23:45 (0.29 < 0.30): the discharge price stays near the prices (chart scale)."""
    from datetime import timedelta

    day = datetime(2026, 12, 15, 0, 0, tzinfo=TZ)
    prices = {int((day + timedelta(minutes=15 * i)).timestamp()): (0.29 if i == 95 else 0.33 + 0.04 * ((i // 4) % 3) / 2)
              for i in range(36, 96)}
    now = datetime(2026, 12, 15, 13, 1, tzinfo=TZ).timestamp()
    s = _settings(wear_ct=5, reserve_enabled=True, reserve_price=0.30, reserve_soc=80)
    r = P.plan(now, prices, 21.4, 39, PROFILE, None, TZ, s, 0.34)
    top = max(prices.values()) + 0.05 + 0.01
    assert max(t for t in r["series"]["threshold"] if t is not None) <= top + 1e-9
    assert r["discharge_price"] <= top + 1e-9
