# Changelog

## [1.22.1] - 2026-12-15

### Fixed
- **Chart scale with the emergency reserve:** when a quarter was below the reserve price, the discharge price could jump to about €5 (the internal penalty for missing the reserve), so the chart scaled to €5 and the price bars looked flat. The discharge price is now never above the highest price in the plan (+ wear), which does not change when the battery discharges.
- **The emergency reserve only requires charging:** the reserve target is now based on what the cheap quarters can charge from the minimum SOC, so the battery may still discharge before the cheap quarters (it then charges more in them). Before, a short cheap period could block discharging before it.

## [1.22.0] - 2026-12-15

### Added
- **Emergency reserve** (Planning, and as a switch and numbers on the device page; default off). When the known prices drop below the reserve price (default 30 ct/kWh), the battery is charged to at least the reserve SOC (default 80 %) in the cheapest quarters below that price, so there is always energy for an emergency such as a power cut. It never charges above the reserve price for it; after the cheap quarters the battery is used as usual. The charge plan shows a 🛟 row with the target and when it is reached; attribute `reserve` on the Mode sensor.

### Fixed
- The Mode sensor now has the attribute `sell_now` (true in a planned sell quarter), as described in the README.

## [1.21.3] - 2026-12-03

### Fixed
- **Total savings is now revenue minus all costs:** the wear cost & discharge margin (default 5 ct per kWh delivered) is subtracted, in addition to the stored energy cost (charging cost incl. efficiency). Energy sold is valued at the feed-in price (sell price sensor) instead of the purchase price. Days already counted keep their old value; new savings are counted this way (also when the history is filled in from the recorder). Attribute `last_saving` shows the `wear`.

### Added
- **Savings per year:** daily savings are kept for 10 years (was 400 days). New periods `this_year`, `previous_year` and `last_365_days` (attributes of Total savings, and this/last year and the total in the Charge plan card). On first start the savings are filled in from the recorder as far back as it keeps history (at least 7, at most 365 days) instead of 7 days.

### Changed
- The switch **Sell energy above sell price** is renamed **Allow selling** (same setting, entity ID unchanged), with a description that matches how selling works since 1.20: the best-paying quarters that make the minimum sell profit and beat own use.
- **README:** every setting with its default and a description, grouped per Configure section, plus one table of all controls on the device page. Outdated parts updated (sell price, total savings, history of 7 days).

## [1.21.2] - 2026-12-03

### Fixed
- **Selling at the sell power again:** in a sell quarter the battery is set to *Power when selling* (default 3500 W), like before 1.20. Since 1.20 the planned power for the quarter was sent instead, which could be lower (e.g. 2524 W).
- The planner plans selling at *Power when selling*, also when *Discharge power* (Planning) is lower.
- Selling no longer drops out in the last minute of a sell quarter (too little time left for one calculation step).

## [1.21.1] - 2026-12-02

### Changed
- **Minimum profit on the energy that is actually sold:** every planned sale is checked against the average purchase of the battery content at that moment: the energy in the battery now (its value, or the stored energy cost) plus what the plan charges before it, at charge price ÷ efficiency. Charging at a high price to sell at a much higher price is planned when the sale still makes the minimum profit (% or ct); quarters that do not are left out and the plan is made again. Before, the sell price was only based on the energy in the battery now, so charging to sell ignored the minimum profit (only the own-use margin counted).
- The sell price per quarter (`series.sell`) follows that average purchase.

## [1.21.0] - 2026-12-02

### Added
- **Minimum sell profit as an amount** (ct/kWh) next to the percentage: sell price = base + wear + amount. Set either one to 0 to leave it out; with both, the higher sell price applies.
- **Minimum sell profit (%)**, **Minimum sell profit (ct)** and **Own use before selling** can be changed on the device page (Controls), like the discharge reaction speed.
- The *Sell price* row in the Charge plan card explains how the sell price is made up and what happens above it. Sell price sensor attribute `profit_ct`.

### Changed
- **Everything in English:** the Dutch translation is removed, so the settings, entities and dialogs are in English whatever the Home Assistant language. All code comments are in English.

## [1.20.0] - 2026-12-02

### Changed
- **Selling in the best quarters:** the sell price is now a minimum, not a trigger. Selling is part of the optimisation: among the quarters above the sell price the planner picks the ones that pay most, for as much energy as the battery can spare. Before, it sold at full power in every discharge quarter above the sell price in time order, so the battery could be empty before the highest peak.
- **The profit percentage is only the minimum** profit on the purchase to sell at full power. With *Sell price based on replacement value* the base is the stored energy value now (recalculated with every plan) instead of a value per quarter.
- Execution follows the plan: *Sell energy above sell price* discharges at full power only in the quarters the plan marks as selling (attribute `sell_now`), at the planned power (at most *Power when selling*).

### Added
- **Own use before selling** (Planning, default 10 ct/kWh): a kWh is only sold when the feed-in price is at least this much higher than what it saves in the house later. If the battery would otherwise be empty while power is still expensive, the energy is kept for the house.
- **4-hour forecast:** with *Estimate prices after the known prices* on, the last known price is assumed to continue for 4 hours after the known prices (shown faded in the Charge schedule card as "forecast"). Nothing is sold in these quarters, and the totals in the charge plan only cover the known prices. The 12-hour estimate from the day before now starts after the forecast.

## [1.19.0] - 2026-11-16

### Added
- Option **Estimate prices after the known prices** (Planning, and as a switch; default on). Before tomorrow's prices are published, energy left at the end of the known prices is valued as if it can be recharged in the next 12 hours at the prices of the same quarters one day earlier. In the morning the battery is then also used at moderate prices (e.g. €0.40) when a cheap night is likely, instead of only above the cheapest remaining price of today. The estimates are only used for this valuation; charging is only planned on known prices.
- The charge plan shows how the stored energy value was determined.

## [1.18.0] - 2026-11-15

### Added
- **MIT license.**
- **Home Assistant Marketplace ready:** GitHub Actions run the HACS/Marketplace validation, `hassfest` and the tests on every push.
- **Tests:** planner tests (prices of 3–4 November 2026) and Home Assistant tests for the config flow, entities, setting switches, reaction speed, stored prices and migration.
- README: installation via the **Marketplace** (Home Assistant 2026.11+), with HACS for older versions.

### Changed
- `frontend` is now an *after* dependency; the dashboard cards are registered whenever the frontend is loaded (as before).

### Fixed
- Discharge settings description: placeholder in quotes rejected by `hassfest`.

## [1.17.0] - 2026-11-03

### Changed
- **More accurate actual savings:** every kWh delivered by the battery is valued at the purchase price of the quarter it was delivered in (split over quarters), minus the stored energy cost.
- SOC drops while the battery holds (0 W), charges or waits for solar are standby consumption and no longer count as savings.

### Added
- *Total savings* attributes `saved_per_kwh` and `last_discharge`.

## [1.16.0] - 2026-11-03

### Added
- Purchase and sell prices are stored locally (also across restarts) and updated with every new reading. When the price sensor is unavailable the stored prices are used; the charge plan shows a ⚠️ row and the Mode sensor has `price_source: stored`.
- The last known battery capacity is used when the capacity sensor is briefly unavailable.

## [1.15.0] - 2026-11-03

### Added
- Option **Sell price based on replacement value** (default on): sell price = (value of the energy in the battery + wear cost) × (1 + profit %), per quarter. Off = based on the stored energy cost as before. Per-quarter values in `series.sell`.

### Changed
- Setting switches update the plan immediately.

## [1.14.0] - 2026-11-03

### Changed
- The discharge price is based on the replacement value only (what recharging later costs), not on what the current content cost.

### Removed
- Option *Use stored energy cost as discharge floor* (migrated away automatically).
