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
Charging only pays off if it saves more later than it costs, including the losses (efficiency, default 85 %) and wear. Charging at €0.40 effectively costs about €0.40 ÷ 0.85 + 3 ct ≈ €0.50 per kWh.
*Example:* charging at 23:45 and 02:15–04:30 at an average of €0.409, for the expensive morning and evening.

**On solar surplus (if enabled):** when you export to the grid, the battery absorbs the surplus, but only while the price is below the discharge price.

### Discharging

The **discharge price** = what 1 kWh in the battery is worth + wear cost & discharge margin.

- **Price above the discharge price** → the battery discharges to your house; the power follows your consumption so that you take (almost) nothing from the grid.
  *Example:* discharge price €0.512, price now €0.550 → discharging.
- **Price below the discharge price** → the battery holds (0 W) and the house uses grid power. The energy is kept for a more expensive moment.

The discharge price changes during the day (dashed line in the chart): when expensive hours are still ahead and cheap recharging is no longer possible, the energy in the battery is worth more.

### Discharging at maximum power (selling)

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

**Configure** opens a menu with four sections.

### Planning

| Setting | Description |
|---|---|
| Purchase price sensor | Quarter-hour or hourly purchase prices in the attributes (Zonneplan, Nordpool, EnergyZero, Tibber, …). Used for charging cost and for the savings of self-consumption from the battery. All known prices are stored locally and updated with every new reading; if the sensor is temporarily unavailable (web service down) the stored prices are used, so planning and execution keep working (shown as a ⚠️ row in the charge plan and attribute `price_source: stored`) |
| Sell price sensor (optional) | Feed-in prices in the same format. Empty = the purchase price is used |
| PV power sensor (optional) | For the stored energy cost: the share of charging covered by PV counts as solar energy. Empty = every SOC increase is priced at the purchase price |
| Consumption profile | `07-10=1.5; 17:30-19=2.5; 22-07=1.0; *=0.4` (kW, `*` = rest of the day). Optional separate weekend profile |
| Charge efficiency | Share of grid energy that ends up in the battery (default 85 %) |
| Wear cost & discharge margin | Battery wear plus extra margin per kWh discharged (ct, default 5). Added to the discharge price, the sell price and the savings after wear |
| Solar energy cost | Cost of an SOC increase without charging from the grid (ct, default 0) |
| Min/max SOC, max charge/discharge power | Battery limits |
| Minimum sell profit (%) | 20 % — sell price = (base + wear cost & discharge margin) × (1 + percentage): the minimum to sell at full power. 0 = not used |
| Minimum sell profit (ct/kWh) | 0 — sell price = base + wear cost & discharge margin + amount. 0 = not used. With both % and ct the higher sell price applies |
| Own use before selling | 10 ct — selling must beat using the energy in the house later by at least this much; otherwise it is kept for the house |
| Sell price based on replacement value | On (default): base = value of the energy in the battery = what recharging it later costs (recalculated with every plan). Off: base = stored energy cost (what the current content cost, incl. charge efficiency) |
| Estimate prices after the known prices | On (default): tomorrow's prices usually arrive in the afternoon. Energy left in the battery at the end of the known prices is valued as if it can be recharged in the next 12 hours at the prices of the same quarters one day earlier (typically a cheap night). Without this the battery would only be used above the cheapest *remaining* price of today, which before noon is often a high threshold. In addition the last known price is assumed to continue for 4 hours (shown faded in the chart), so that the last quarters are not planned as if the world ends there. Charging and selling are only carried out on known prices |

### Grid & Battery settings

The battery entities and the grid meter (e.g. P1). Used by Battery charge settings and Battery discharge settings; the mode is set first, then the power.

| Setting | Default |
|---|---|
| Battery total capacity sensor | `sensor.buiten_anker_solix_battery_capacity` (kWh or Wh) |
| Battery state of charge sensor | `sensor.buiten_anker_solix_soc` (%) |
| Mode entity (select) | `select.buiten_anker_solix_grid_flow` |
| Option when charging / when discharging | `charge` / `discharge` |
| Power entity (number) | `number.buiten_anker_solix_target_grid_power` |
| Grid export sensor (power production) | `sensor.power_production` (W or kW) |
| Grid import sensor (power consumption) | `sensor.power_consumption` (W or kW) |

### Battery charge settings

Executed while the **Execute battery plan** switch is on (its state is kept across restarts).

**Charge by plan**

| Setting | Default |
|---|---|
| Charge by plan | on (off = the planner's charge windows are not executed) |
| Always charge at max charge power | off (= the planned charge power of the quarter) |
| Power after charging | 0 W — after a charge window the battery returns once to the discharge option with this power |
| Return to discharge setting when switched off | on |

**Charge on solar surplus** — outside charge windows the charge power follows the grid export, like the original Node-RED flow: measure export − import every 3 s (only while the PV sensor produces > 1 W), adjust every 15 s by 0.6 × the average (max +400 / −1000 W per step), limited between 0 and the maximum, 0 W below the minimum (200 W). By default only while the price is below the discharge price. Without sun `charge` with 0 W is sent (hold the battery).

| Setting | Default |
|---|---|
| Charge on solar surplus | off |
| PV production sensor | `sensor.growatt_solar_ac_power` |
| Minimum / maximum charge power | 200 W / 3500 W |
| Only when the price is below the discharge price | on |

### Battery discharge settings

With its own on/off switch (default off). Works like the original Node-RED discharge flow and uses the battery control and grid meter from Grid & Battery settings; the form shows which entities:

- **price > discharge price** and SOC above the minimum: mode `discharge`, the power follows the consumption so that grid import goes towards 0 W (measure import − export every 3 s, adjust at the chosen reaction speed (default every 20 s by 0.25 × the average), limited 0 – max, 0 W below 100 W, rounded to 50 W, only sent on ≥ 100 W change; after 5 cycles against a limit it takes over the current battery setting). On start it continues from the current discharge power (not from 0 W) and after a short interruption (< 10 min) from its last value;
- **a planned sell quarter** (purple in the chart): discharge at *Power when selling* (default 3500 W) = export. The planner picks these quarters: above the sell price, the best-paying ones, and only when selling beats using the energy in the house later;
- **price ≤ discharge price**, or the car is charging (and no solar surplus charging): power 0 W.

| Setting | Default |
|---|---|
| Control discharging | off |
| Do not discharge below SOC | 2 % |
| Minimum / maximum discharge power | 100 W / 3500 W |
| Reaction speed | 4 — slider 1 (slow) … 10 (fast). Slow: short consumption peaks (kettle, oven switching) are ignored and only sustained changes are followed (1 = adjust every 60 s). Fast: shorter peaks are followed too (10 = every 5 s). 4 = every 20 s by 0.25 × the import, like the Node-RED flow |
| Hysteresis | 1 ct (once discharging, only stop when the price drops this much below the discharge price) |
| Do not discharge while the car is charging | on — while the car charger sensor is above 0 W the battery does not discharge (0 W), so the car is not charged from the battery |
| Car charger power sensor | `sensor.charger_power_active_import` (W or kW; empty = not used) |
| Allow selling | on — on: the planner plans selling in the best-paying quarters that make the minimum sell profit and beat own use; in those quarters discharge at *Power when selling* and export to the grid. Off: never export, only discharge to your own consumption; the planner does not plan selling |
| Power when selling | 3500 W |

**Priority:** charge window of the planner → discharging (above the discharge price) → solar surplus charging (below the discharge price) → otherwise return once to the discharge setting.

Execution: after every new plan, every quarter and every minute the desired state is compared with the current one; only when it differs the mode and then the power are set. If the plan is older than 20 minutes or failed, the battery returns to the discharge setting (never keep charging at high prices). The switch attributes show the target mode (`target_mode`: `charge`, `solar`, `dis`, `dis_hold`, `dis_sell`, `released`), the last command, errors (`last_error`) and the regulators (`solar_status`, `discharge_status`).

## Sensors

| Sensor | Content |
|---|---|
| Mode | `charge` / `discharge` / `idle` according to the plan. Attributes: ranges, report, plain text (`text`) and per-quarter series (`series`) |
| Charge power | Planned charge power now (W) |
| Discharge power | Expected discharge power now (W) |
| Discharge price | Value of 1 kWh in the battery (attribute `energy_value`) + wear cost & discharge margin (€/kWh) for the **current** quarter: above this price the battery discharges. The threshold differs per quarter (dashed line in the chart, `series.threshold`) |
| Sell price | Stored energy value (or with the option off the stored energy cost) + wear cost & discharge margin + minimum profit (% and/or ct, the higher one). Attributes `profit_pct`, `profit_ct`, `base` |
| Stored energy cost | Weighted average price per kWh **in** the battery (incl. efficiency losses). Attribute `source`: history / live / manual / estimate |
| SOC end of plan | Expected SOC at the end of the known prices |
| Expected savings | What the plan yields until the end of the known prices (€): avoided purchase + export − charging cost, corrected for more/less stored energy at the end. Attribute `after_wear` |
| Total savings | Running total of the actual savings (€, `state_class: total` → long-term statistics): per kWh delivered by the battery (SOC drop) the purchase price of **that quarter** − the stored energy cost. SOC drops while the battery holds (0 W), charges or waits for solar are standby consumption and do not count. Attributes: `today`, `yesterday`, `this_week`, `previous_week`, `this_month`, `previous_month`, `kwh_from_battery`, `saved_per_kwh` and `last_discharge` (kWh, price, cost, saved) |

## Switches (Controls)

All on/off settings are also available as switches on the integration's device page (under **Controls**), so they can be used in dashboards and automations. A change takes effect immediately (no reload) and is stored in the settings, so **Configure** shows the same value.

| Switch | Setting |
|---|---|
| Execute battery plan | Main switch: control the battery according to the plan |
| Charge by plan | Battery charge settings → Charge by plan |
| Always charge at max charge power | Battery charge settings → Charge by plan |
| Return to discharge setting when switched off | Battery charge settings → Charge by plan |
| Charge on solar surplus | Battery charge settings → Charge on solar surplus |
| Solar charging only below discharge price | Battery charge settings → Charge on solar surplus |
| Discharge to consumption | Battery discharge settings → Control discharging |
| Allow selling | Battery discharge settings (off = never export, only discharge to consumption) |
| Sell price based on replacement value | Planning |
| Estimate prices after the known prices | Planning |
| Do not discharge while car is charging | Battery discharge settings |

Also on the device page, under Controls, so you can change them without opening Configure:

| Setting | Explanation |
|---|---|
| Discharge reaction speed | Slider 1–10 |
| Minimum sell profit (%) | Minimum profit on the purchase to sell at full power, as a percentage. 0 = not used |
| Minimum sell profit (ct) | The same as an amount per kWh. 0 = not used. With both, the higher sell price applies |
| Own use before selling | Selling must beat using the energy in the house later by at least this many ct/kWh |

The **Charge plan** card explains the current sell price in the *Sell price* row: how it is made up from these settings and what happens above it.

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

Every kWh the battery delivers yields (value − stored energy cost − wear cost & discharge margin). The value is the purchase price of that quarter, or while selling the feed-in price (sell price sensor, otherwise the purchase price). The stored energy cost already includes charging cost and efficiency. *Example:* 1 kWh at €1.20 with a stored energy cost of €0.40 and 5 ct wear saves €0.75. A discharge that spans two quarters is split over both prices. Standby SOC drops (battery holding at 0 W, charging, waiting for solar) are not counted. Daily totals are stored and, on first start, filled in from the recorder history (10 days by default).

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
```

Bar chart per day (or `period: week` / `month`):

```yaml
type: statistics-graph
entities: [sensor.accu_planner_total_savings]
stat_types: [change]
period: day
chart_type: bar
days_to_show: 30
```

HA statistics start when the sensor is created; the attributes also contain the days filled in from history.

## Stored energy cost

On every SOC increase the energy is added at the purchase price of that moment ÷ efficiency (with a PV sensor: the solar share at the solar energy cost). Discharging does not change the average. If no stored cost exists yet, the integration calculates it on start from the recorder history of the last 7 days (SOC, purchase price and PV).

## Service

`accu_planner.set_cost_price` with `cost_ct: 21.5` sets the stored energy cost manually.

## How the planning works

Dynamic programming over the battery content (steps of 0.05 kWh) until the end of the known prices, plus (option *Estimate prices after the known prices*) 4 hours in which the last known price is assumed to continue. For every quarter the planner chooses charge, idle or discharge so that the total energy bill is minimal:

- charging costs purchase price ÷ efficiency per kWh in the battery;
- discharging saves the purchase price (self-consumption); exporting (only in known quarters above the sell price, up to *Power when selling*) counts as feed-in price − *Own use before selling*. The planner therefore sells in the best-paying quarters, and only when that beats using the energy in the house later. Every kWh discharged costs the wear cost & discharge margin;
- energy still in the battery at the end is worth what recharging in the cheapest quarters costs: the remaining quarters plus (option *Estimate prices after the known prices*) the 12 hours after them, estimated from the day before.

The discharge price does **not** depend on what the energy in the battery cost in the past (that money is already spent). It depends on what it costs to put that kWh back later: if the battery can be recharged at 0.37 after discharging at 0.48, discharging pays off (0.37 ÷ 0.85 + wear < 0.48), even if the current content was charged at 0.40. The same holds for the sell price (option *Sell price based on replacement value*, default on). The stored energy cost is then only used for the savings figures.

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
