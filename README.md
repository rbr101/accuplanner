# Accu Planner
Home Assistant custom integration that plans and executes charging and discharging of a home battery based on dynamic quarter-hour electricity prices.

This is a custom homeassistant integration that manages energy efficiency for a home battery, dynamic energy prices and solar setup.
I started in nodered and tested it for a few months, now everything seems to work fine and it can run autonomous.
I used vibe coding to create an home assistant integration which i'm using now.

Tested with Anker solarbank MAX AC battery and zonneplan prices

![Charge schedule card](https://raw.githubusercontent.com/rbr101/accuplanner/main/images/charge-schedule-card.png)

## In short: when does the battery charge, discharge and sell?

### Charging

**By plan:** the planner looks at all known quarter-hour prices (up to the end of tomorrow) and charges in the **cheapest quarters**, only as much as is needed for the expensive moments that follow.
Charging only pays off if it saves more later than it costs, including the losses (efficiency, default 85 %) and wear. Charging at €0.40 effectively costs about €0.40 ÷ 0.85 + 5 ct wear ≈ €0.52 per kWh.
*Example:* charging at 23:45 and 02:15–04:30 at an average of €0.409, for the expensive morning and evening.

**On solar surplus (if enabled):** when you export to the grid, the battery absorbs the surplus, but only while the price is below the discharge price.

### Discharging

The **discharge price** = what 1 kWh in the battery is worth + wear cost & discharge margin.

- **Price above the discharge price** → the battery discharges to your house; the power follows your consumption so that you take (almost) nothing from the grid.
  *Example:* discharge price €0.512, price now €0.550 → discharging.
- **Price below the discharge price** → the battery holds (0 W) and the house uses grid power. The energy is kept for a more expensive moment.

The discharge price changes during the day (dashed line in the chart): when expensive hours are still ahead and cheap recharging is no longer possible, the energy in the battery is worth more.

### Selling

The **sell price** = stored energy value + wear cost + the minimum profit. The minimum profit is a **percentage** (× (1 + percentage)) and/or an **amount** in ct/kWh (+ amount); set one of them to 0 to leave it out. With both, the higher sell price applies; with both at 0 there is no minimum profit. The stored energy value is what recharging that kWh later costs (like the discharge price); it is recalculated with every plan. With *Sell price based on replacement value* off, the stored energy cost (what the current content cost) is used instead.
*Example:* (€0.435 + €0.03) × 1.75 = **€0.814** with 75 %, or €0.435 + €0.03 + 20 ct = **€0.665** with 20 ct.

The sell price is a **minimum**: reaching it does not mean the battery sells straight away.

- The planner looks at all quarters above the sell price and sells in the **quarters that pay most**, only as much as the battery can spare. In those quarters it discharges at full power (default 3500 W); whatever the house does not use is exported and sold.
  *Example:* a morning peak of €1.00 and an evening peak of €1.26 → it sells at 17:45–19:00 (purple strip), not already in the morning.
- **Your own house comes first** (setting *Own use before selling*, default 10 ct): a kWh is only sold when the feed-in price is at least that much higher than what the kWh saves in the house later. If the battery would otherwise run empty while power is still expensive, it keeps the energy for the house. *Example:* selling at €1.26 while the house would later buy at €1.20 → kept for the house.

- **Charging to sell:** energy the planner charges is added to the purchase at charge price ÷ efficiency (an average over the battery content, like the stored energy cost). So it also charges at a high price to sell at a much higher one, as long as that sale still makes the minimum profit on the average purchase. *Example:* 30 ct profit, charging at €0.80 (€0.94 in the battery) and selling at €1.30 → planned (≥ €0.94 + 5 ct wear + 30 ct); with 40 ct it is not.

**The minimum profit (% or ct) is the minimum profit on the purchase:** below the sell price it never sells. The own-use margin decides whether selling is better than using the energy yourself.

### Per quarter, in order

1. Charge quarter in the plan → **charge**
2. One of the planned sell quarters → **full power discharge + sell**
3. Price > discharge price → **discharge to consumption**
4. Solar surplus and price below the discharge price → **charge from the surplus**
5. Otherwise → **hold** (0 W)

## Installation

### Marketplace (Home Assistant 2026.11 and newer)
HACS is built into Home Assistant as the **Marketplace** since 2026.11.

1. Go to **Settings → Marketplace**. The first time, accept the risk notice; until you do, you can browse but not install.
2. Select **Add from link** and enter `https://github.com/rbr101/accuplanner`. Adding a repository by link needs a GitHub connection: Home Assistant shows a code that you enter on GitHub.
3. Open **Accu Planner** and select **Install** (twice: on the page and in the dialog).
4. Restart Home Assistant when **Settings → System → Repairs** asks for it, and refresh your browser once so the cards load.

Updates show up in the Marketplace when a new release is published. After an update, restart Home Assistant (Repairs shows a "Restart required" entry) and refresh the browser (Ctrl+F5).

<details>
<summary>Older Home Assistant (before 2026.11) with HACS</summary>

1. HACS → ⋮ → *Custom repositories* → add `https://github.com/rbr101/accuplanner`, type **Integration**.
2. Install **Accu Planner** and restart Home Assistant.

When you upgrade to 2026.11, HACS moves to the Marketplace automatically and keeps this integration and its updates.
</details>

### Manual
Copy `custom_components/accu_planner` to `<config>/custom_components/` and restart Home Assistant.

### Add the integration
**Settings → Devices & services → Add integration → Accu Planner**.
All settings can be changed later via **Configure** on the integration.

## Settings

All settings are under **Settings → Devices & services → Accu Planner → Configure**. The menu has four sections. The most used settings are also on the device page as switches and numbers (see [Controls on the device page](#controls-on-the-device-page)); a change there takes effect immediately and is the same setting as in **Configure**.

### Planning

What the planner knows about prices, your consumption and the battery, and what it may cost.

**Prices**

| Setting | Default | Description |
|---|---|---|
| Purchase price sensor | `sensor.zonneplan_tariff` | Sensor with quarter-hour or hourly purchase prices in its attributes (Zonneplan, Nordpool, EnergyZero, Tibber, …). Hourly prices are split into quarters. All known prices are stored locally; if the sensor is temporarily unavailable the stored prices are used, so planning and execution keep working (⚠️ row in the charge plan, attribute `price_source: stored`). |
| Sell price sensor | empty | Optional. Feed-in prices in the same format. Empty = you get the purchase price for energy you export. Used for selling and for the savings while selling. |
| Estimate prices after the known prices | on | Tomorrow's prices usually arrive in the afternoon. On: after the last known price the planner assumes that price continues for 4 hours (faded in the chart, "forecast"), and values energy still in the battery after that as if it can be recharged in the 12 hours after, at the prices of the same quarters one day earlier (usually a cheap night). The battery is then also used at moderate prices in the morning when a cheap night is likely. Charging and selling are only carried out on known prices. Off: the plan ends at the last known price, so before noon the battery tends to stay full. Keep this on. |
| Recalculate every | 5 min | How often the plan is made again. It is also made again at every new quarter and when the SOC or the prices change. |

**Consumption**

| Setting | Default | Description |
|---|---|---|
| Consumption profile | `07-10=1.5; 17-19=2.5; 19-22=1.5; 22-07=1.0; *=0.4` | Expected house consumption in kW per time block, `from-to=kW` separated by `;`. Blocks may cross midnight (`22-07`), times may have minutes (`17:30-19`), `*` is the rest of the day. The planner uses it to decide how much energy the house needs from the battery and how much is left to sell. |
| Weekend consumption profile | empty | Optional. Same format, for Saturday and Sunday. Empty = the weekday profile. |

**Battery**

| Setting | Default | Description |
|---|---|---|
| Charge efficiency | 85 % | Round-trip efficiency: the share of grid energy that comes back out of the battery. Charging at €0.40 costs €0.40 ÷ 0.85 = €0.47 per kWh in the battery. Counted once, at charging. |
| Max charge power | 3300 W | The charge power the planner plans with. |
| Max discharge power | 3500 W | The discharge power the planner plans with for your own consumption. Selling uses *Power when selling* (Battery discharge settings). |
| Minimum SOC | 5 % | The plan never goes below this. |
| Maximum SOC | 100 % | The plan never charges above this. |

**Costs**

| Setting | Default | Description |
|---|---|---|
| Wear cost & discharge margin | 5 ct/kWh | Battery wear plus an extra margin per kWh that comes out of the battery, for own use and for selling. Added to the discharge price and the sell price, and subtracted from the savings. Higher = the battery is used only for larger price differences. |
| Solar energy cost | 0 ct/kWh | What energy from your solar panels costs when it charges the battery (with a PV power sensor). 0 = free. Set it to your feed-in price if you would otherwise export that energy. |
| PV power sensor | empty | Optional, for the stored energy cost: the part of a charge covered by PV counts at the solar energy cost instead of the purchase price. |

**Selling** (only used when *Allow selling* is on, see Battery discharge settings)

| Setting | Default | Description |
|---|---|---|
| Minimum sell profit (%) | 20 % | Minimum profit on the purchase before the battery may sell: sell price = (purchase + wear) × (1 + percentage). 0 = not used. |
| Minimum sell profit (ct/kWh) | 0 ct | The same as a fixed amount: sell price = purchase + wear + amount. 0 = not used. With both a percentage and an amount, the higher sell price applies; with both at 0, any profit above wear is enough. Use one of the two. |
| Own use before selling | 10 ct/kWh | Selling must yield at least this much more than what the energy saves in the house later. *Example:* with 5 ct the battery sells at €1.26 even if the house buys at €1.20 an hour later; with 10 ct it keeps the energy for the house. 0 = sell whenever that pays more. |
| Sell price based on replacement value | on | What "purchase" means for the energy that is in the battery now. On: what recharging it later costs (recalculated with every plan; low when a cheap night is coming). Off: what it actually cost (the stored energy cost, e.g. €0.404). Energy the planner charges later always counts at charge price ÷ efficiency. Turn it off if you want the minimum profit measured against what you paid. |

**Emergency reserve**

| Setting | Default | Description |
|---|---|---|
| Emergency reserve | off | On: when the known prices drop below the reserve price, the battery is charged to at least the reserve SOC, so there is energy for an emergency such as a power cut. The planner charges in the **cheapest quarters below the reserve price** and makes sure the reserve SOC is reached at the end of the last of those quarters. It never charges above the reserve price for it; if those quarters are not enough to reach the reserve SOC from the minimum SOC, the target is what they can reach (the charge plan says so). Discharging before the cheap quarters stays possible; it then charges more in them. After that the battery is used as usual, also below the reserve SOC. Needs *Charge by plan* (Battery charge settings) to be carried out. |
| Emergency reserve below price | 30 ct/kWh | Below this purchase price the reserve is charged. |
| Emergency reserve SOC | 80 % | The SOC the battery is charged to. |

The charge plan shows a 🛟 row with the target and the time it is reached, or that there are no prices below the reserve price.

*Example sell price*, energy charged at €0.80 with 85 % efficiency, 5 ct wear and 20 ct minimum profit: €0.80 ÷ 0.85 = €0.94 + €0.05 + €0.20 = **€1.19**. Below that the battery does not sell this energy.

### Grid & Battery settings

The battery entities and the grid meter (e.g. P1). Used to read the battery and, when *Execute battery plan* is on, to control it: first the mode is set, then the power.

| Setting | Default | Description |
|---|---|---|
| Battery total capacity sensor | `sensor.buiten_anker_solix_battery_capacity` | Total capacity in kWh or Wh. If it is briefly unavailable, the last known capacity is used. |
| Battery state of charge sensor | `sensor.buiten_anker_solix_soc` | State of charge in %. |
| Mode entity (select) | `select.buiten_anker_solix_grid_flow` | The select (or input_select) that switches the battery between charging and discharging. |
| Option when charging | `charge` | Option of the mode entity for charging. |
| Option when discharging | `discharge` | Option of the mode entity for discharging, also used after charging. |
| Power entity (number) | `number.buiten_anker_solix_target_grid_power` | The number (or input_number) that sets the charge or discharge power in W. Values are limited to its `min`/`max` and rounded to its `step`. |
| Grid export sensor | `sensor.power_production` | Power fed into the grid (W or kW). Used for charging on solar surplus and for discharging to consumption. |
| Grid import sensor | `sensor.power_consumption` | Power drawn from the grid (W or kW). |

### Battery charge settings

Carried out while the **Execute battery plan** switch is on (its state is kept across restarts).

**Charge by plan** — charge windows of the planner always take precedence.

| Setting | Default | Description |
|---|---|---|
| Charge by plan | on | Off: the planner's charge windows are not carried out (solar surplus charging and discharging still work). |
| Always charge at max charge power | off | Off: charge at the planned power of the quarter. On: always at *Max charge power*. |
| Power after charging | 0 W | After a charge window the battery returns once to the discharge option with this power. |
| Return to discharge setting when switched off | on | When *Execute battery plan* is switched off, or the plan is older than 20 minutes or failed, the battery returns to the discharge setting (it never keeps charging at high prices). |

**Charge on solar surplus** — outside charge windows the charge power follows the grid export, like the original Node-RED flow: measure export − import every 3 s (only while the PV sensor produces > 1 W), adjust every 15 s by 0.6 × the average (max +400 / −1000 W per step), limited between 0 and the maximum, 0 W below the minimum. Without sun `charge` with 0 W is sent (hold the battery).

| Setting | Default | Description |
|---|---|---|
| Charge on solar surplus | off | Let the battery absorb solar energy that would otherwise be exported. |
| PV production sensor | `sensor.growatt_solar_ac_power` | The regulator only measures while this sensor produces > 1 W. Empty = always measure. |
| Minimum charge power | 200 W | Below this target 0 W is sent. |
| Maximum charge power | 3500 W | Upper limit of the solar charge power. |
| Only when the price is below the discharge price | on | Above the discharge price the battery is left to Battery discharge settings (it discharges instead of storing solar energy). |

### Battery discharge settings

Discharging to the house and selling. Carried out while **Execute battery plan** is on.

- **A planned sell quarter** (purple in the chart): mode `discharge` at *Power when selling* = export. The planner picks these quarters (see [Selling](#selling)).
- **Price above the discharge price** and SOC above the minimum: mode `discharge`, the power follows the consumption so that grid import goes towards 0 W (measure import − export every 3 s, adjust at the reaction speed, limited between 0 and the maximum, 0 W below the minimum, rounded to 50 W, only sent on a change of ≥ 100 W; after 5 cycles against a limit it takes over the current battery setting). On start it continues from the current discharge power, and after a short interruption (< 10 min) from its last value.
- **Price at or below the discharge price**, or the car is charging (and no solar surplus charging): power 0 W.

| Setting | Default | Description |
|---|---|---|
| Control discharging | off | Main switch for discharging and selling. Off: Accu Planner only controls charging; something else (e.g. the battery's own app) controls discharging. |
| Do not discharge below SOC | 2 % | The battery stops discharging at this SOC. |
| Minimum discharge power | 100 W | Below this target 0 W is sent. |
| Maximum discharge power | 3500 W | Upper limit when discharging to consumption. |
| Reaction speed | 4 | 1 (slow) … 10 (fast): how fast the discharge power follows your consumption. Slow: short peaks (kettle, oven switching) are ignored (1 = adjust every 60 s). Fast: shorter peaks are followed too (10 = every 5 s). 4 = every 20 s by 0.25 × the import, like the Node-RED flow. |
| Hysteresis | 1 ct/kWh | Once discharging, keep discharging until the price drops this much below the discharge price. Prevents switching on and off when the discharge price moves with the SOC. |
| Do not discharge while the car is charging | on | While the car charger sensor is above 0 W the battery does not discharge, so the car is not charged from the battery. |
| Car charger power sensor | `sensor.charger_power_active_import` | Power of the car charger (W or kW). Empty = not used. |
| Allow selling | on | On: the battery may sell (export) energy in the quarters the planner picks. Off: it never exports, only discharges to your own consumption, and the planner does not plan selling. |
| Power when selling | 3500 W | The power the battery discharges at in a sell quarter. Whatever the house does not use is exported. The planner plans sales at this power. |

### Controls on the device page

On the device page (**Settings → Devices & services → Accu Planner → device**, under **Controls**) and usable in dashboards and automations:

| Control | Type | Setting |
|---|---|---|
| Execute battery plan | switch | Main switch: control the battery according to the plan. Attributes: `target_mode` (`charge`, `solar`, `dis`, `dis_hold`, `dis_sell`, `released`), `last_command`, `last_error`, `solar_status`, `discharge_status` |
| Charge by plan | switch | Battery charge settings |
| Always charge at max charge power | switch | Battery charge settings |
| Return to discharge setting when switched off | switch | Battery charge settings |
| Charge on solar surplus | switch | Battery charge settings |
| Solar charging only below discharge price | switch | Battery charge settings |
| Discharge to consumption | switch | Battery discharge settings → Control discharging |
| Allow selling | switch | Battery discharge settings |
| Do not discharge while car is charging | switch | Battery discharge settings |
| Sell price based on replacement value | switch | Planning |
| Estimate prices after the known prices | switch | Planning |
| Discharge reaction speed | number (1–10) | Battery discharge settings → Reaction speed |
| Minimum sell profit (%) | number | Planning |
| Minimum sell profit (ct) | number | Planning |
| Own use before selling | number | Planning |
| Emergency reserve | switch | Planning |
| Emergency reserve below price | number (ct/kWh) | Planning |
| Emergency reserve SOC | number (%) | Planning |

The **Charge plan** card explains the current sell price in its *Sell price* row: how it is made up from these settings and what happens above it.

## Sensors

| Sensor | Content |
|---|---|
| Mode | `charge` / `discharge` / `idle` according to the plan. Attributes: ranges, report, plain text (`text`) and per-quarter series (`series`) |
| Charge power | Planned charge power now (W) |
| Discharge power | Expected discharge power now (W) |
| Discharge price | Value of 1 kWh in the battery (attribute `energy_value`) + wear cost & discharge margin (€/kWh) for the **current** quarter: above this price the battery discharges. The threshold differs per quarter (dashed line in the chart, `series.threshold`) |
| Sell price | Information only: the minimum sell price for the energy in the battery now = stored energy value (or with *Sell price based on replacement value* off the stored energy cost) + wear cost & discharge margin + minimum profit (% and/or ct, the higher one). Below it the battery never sells; above it, it only sells in the quarters the plan picks (attribute `sell_now` on Mode). Attributes `profit_pct`, `profit_ct`, `base` |
| Stored energy cost | Weighted average price per kWh **in** the battery (incl. efficiency losses). Attribute `source`: history / live / manual / estimate |
| SOC end of plan | Expected SOC at the end of the known prices |
| Expected savings | What the plan yields until the end of the known prices (€): avoided purchase + export − charging cost, corrected for more/less stored energy at the end. Attribute `after_wear` |
| Total savings | Running total of the actual savings (€, `state_class: total` → long-term statistics): per kWh delivered by the battery (SOC drop) the purchase price of **that quarter** (while selling the feed-in price) − the stored energy cost − wear cost & discharge margin, see [Savings](#savings). SOC drops while the battery holds (0 W), charges or waits for solar are standby consumption and do not count. Attributes per period (`today` … `this_year`, `previous_year`, `last_365_days`, see [Savings](#savings)), `kwh_from_battery`, `saved_per_kwh` and `last_discharge` (kWh, price, cost, saved) |

## Dashboard cards

The integration ships two cards (no extra installation). After installing/restarting, refresh the browser once.

```yaml
type: custom:accu-planner-card
# optional (without entity the card finds the Accu Planner Mode sensor itself):
entity: sensor.accu_planner_mode
title: Charge schedule
hours_back: 4        # hours back (max 24)
hours_ahead: 28      # hours ahead (fixed window; grey where prices are not yet known)
# or like the plotly-graph card:  hours_to_show: 32  +  time_offset: 28h  (= 4 back, 28 ahead)
height: 230
show_soc: true       # SOC as a blue line (right axis)
```

![Charge schedule card](https://raw.githubusercontent.com/rbr101/accuplanner/main/images/charge-schedule-card.png)

**Charge schedule** (`custom:accu-planner-card`): quarter-hour prices (green → red) in a fixed time window, up to 24 hours back with what was planned and the measured SOC (drawn fainter), charge quarters (●), discharge quarters (▼), export quarters ($) with a coloured strip below, the discharge price (dashed line), the expected SOC and a tooltip per quarter.

**Charge plan** (`custom:accu-planner-plan-card`): now, stored energy cost and value, charge/discharge/sell times, expected and actual savings, expected SOC per mode change, discharge price and sell price.

<img src="https://raw.githubusercontent.com/rbr101/accuplanner/main/images/charge-plan-card.png" alt="Charge plan card" width="500">

```yaml
type: custom:accu-planner-plan-card
# entity is optional, like the chart
max_steps: 12        # number of SOC changes before 'show all' appears
```

## Savings

Every kWh the battery delivers yields (value − stored energy cost − wear cost & discharge margin). The value is the purchase price of that quarter, or while selling the feed-in price (sell price sensor, otherwise the purchase price). The stored energy cost already includes charging cost and efficiency. *Example:* 1 kWh at €1.20 with a stored energy cost of €0.40 and 5 ct wear saves €0.75. A discharge that spans two quarters is split over both prices. Standby SOC drops (battery holding at 0 W, charging, waiting for solar) are not counted. Daily totals are stored for up to 10 years. On first start (no savings stored yet) they are filled in from the recorder history, as far back as the recorder keeps it (`purge_keep_days`, default 10 days; at least 7, at most 365).

The **Total savings** sensor has an attribute per period: `today`, `yesterday`, `this_week`, `previous_week`, `this_month`, `previous_month`, `this_year`, `previous_year`, `last_7_days`, `last_30_days`, `last_365_days`, plus `total`. The Charge plan card shows today, yesterday, this/last week, month and year, and the total.

Per period, without extra sensors, with the standard HA cards on **Total savings** (check the entity ID under Settings → Entities):

```yaml
type: grid
columns: 3
cards:
  - type: statistic
    entity: sensor.accu_planner_total_savings
    name: Today
    stat_type: change
    period: { calendar: { period: day } }
  - type: statistic
    entity: sensor.accu_planner_total_savings
    name: This week
    stat_type: change
    period: { calendar: { period: week } }
  - type: statistic
    entity: sensor.accu_planner_total_savings
    name: This month
    stat_type: change
    period: { calendar: { period: month } }
  - type: statistic
    entity: sensor.accu_planner_total_savings
    name: Yesterday
    stat_type: change
    period: { calendar: { period: day, offset: -1 } }
  - type: statistic
    entity: sensor.accu_planner_total_savings
    name: Last week
    stat_type: change
    period: { calendar: { period: week, offset: -1 } }
  - type: statistic
    entity: sensor.accu_planner_total_savings
    name: Last month
    stat_type: change
    period: { calendar: { period: month, offset: -1 } }
  - type: statistic
    entity: sensor.accu_planner_total_savings
    name: This year
    stat_type: change
    period: { calendar: { period: year } }
  - type: statistic
    entity: sensor.accu_planner_total_savings
    name: Last year
    stat_type: change
    period: { calendar: { period: year, offset: -1 } }
```

Bar chart per day (or `period: week` / `month`; per month over the last year: `period: month` with `days_to_show: 365`):

```yaml
type: statistics-graph
entities: [sensor.accu_planner_total_savings]
stat_types: [change]
period: day
chart_type: bar
days_to_show: 30
```

HA long-term statistics are kept forever (they are not purged with the recorder history) and start when the sensor is created; the attributes also contain the days filled in from history.

## Stored energy cost

On every SOC increase the energy is added at the purchase price of that moment ÷ efficiency (with a PV sensor: the solar share at the solar energy cost). Discharging does not change the average. If no stored cost exists yet, the integration calculates it on start from the recorder history of the last 7 days (SOC, purchase price and PV).

## Service

`accu_planner.set_cost_price` with `cost_ct: 21.5` sets the stored energy cost manually.

## How the planning works

Dynamic programming over the battery content (steps of 0.05 kWh) until the end of the known prices, plus (option *Estimate prices after the known prices*) 4 hours in which the last known price is assumed to continue. For every quarter the planner chooses charge, idle or discharge so that the total energy bill is minimal:

- charging costs purchase price ÷ efficiency per kWh in the battery;
- discharging saves the purchase price (self-consumption); exporting (only in known quarters above the sell price, up to *Power when selling*) counts as feed-in price − *Own use before selling*. The planner therefore sells in the best-paying quarters, and only when that beats using the energy in the house later. Every kWh discharged costs the wear cost & discharge margin;
- energy still in the battery at the end is worth what recharging in the cheapest quarters costs: the remaining quarters plus (option *Estimate prices after the known prices*) the 12 hours after them, estimated from the day before.

The discharge price does **not** depend on what the energy in the battery cost in the past (that money is already spent). It depends on what it costs to put that kWh back later: if the battery can be recharged at 0.37 after discharging at 0.48, discharging pays off (0.37 ÷ 0.85 + wear < 0.48), even if the current content was charged at 0.40. For the energy in the battery now, the sell price uses the same replacement value (option *Sell price based on replacement value*, default on) or, with the option off, the stored energy cost. Every planned sale is checked against the average purchase of the battery content at that moment, including what the plan charges before it at charge price ÷ efficiency; quarters below the minimum profit are left out and the plan is made again.

Because the whole horizon is considered at once, the battery only charges what is needed if cheaper charging is possible later (e.g. at night or in the midday dip). The discharge price is the value of the next kWh on the planned path + wear cost & discharge margin.

## Icon

The integration ships its own icon and logo (light and dark) in `custom_components/accu_planner/brand/`. Home Assistant 2026.3 and newer shows them automatically; older versions show a placeholder.

## Development

```bash
pip install pytest pyyaml numpy                    # planner tests only
pip install pytest-homeassistant-custom-component  # full Home Assistant tests
pytest
```

Every push is checked by GitHub Actions: HACS/Marketplace validation, `hassfest` and the tests.

## License

[MIT](LICENSE)
