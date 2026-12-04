# AShare Copilot Domain Context

Core domain vocabulary for `ashare-copilot`, an AI-assisted A-share decision guardrail, single-stock backtesting, and trade review system where all final broker orders are placed manually by the user.

## Language

### Strategy Tracks & Pools

**Track A**:
The primary capital track (default cap 75%) for fundamental plus right-side trend swing positions held over weeks to months.
_Avoid_: Value bucket, long-term account

**Track B**:
The isolated tactical track (default cap 25%) for market mainline and leading-theme momentum trades held over days to two weeks.
_Avoid_: Short-term gambling pool, speculative account

**Watchlist Pool**:
The tiered stock registry partitioned by track into Observation (watching), Ready (researched and awaiting entry), and Holding (active position).
_Avoid_: Stock list, favorites

### Plans, Execution & Guardrails

**Strategy Draft**:
An unconfirmed trading plan proposal—created in AI conversation or submitted by an external Agent—that can be iteratively refined and single-stock backtested before commitment.
_Avoid_: Active strategy, order draft

**Locked Plan**:
A user-confirmed trading plan binding one stock to a single track, position cap, entry conditions, stop-loss, and two-stage exit rules as the baseline for monitoring and review.
_Avoid_: Trade order, alert rule

**Remedy Plan**:
A follow-up tracking plan attached after an unplanned real-world purchase so an existing holding still receives stop-loss and exit monitoring.
_Avoid_: Retroactive draft

**Left-Side Trial**:
An explicitly tagged entry setup on a stock that has not yet met right-side stabilization conditions, capped at 1/3 of the stock's total planned position for the first tranche.
_Avoid_: Dip buying, bottom fishing

**Two-Stage Exit**:
The default take-profit structure separating a small optional relief reduction (20%–30% at breakeven or resistance) from the core position (70%–80%), which exits only on trend breakdown or sector ebb signals.
_Avoid_: Partial sell, profit taking

### Monitoring, Backtesting & Review

**Single-Stock Backtest**:
A deterministic historical simulation on one stock's price and volume bars—enforcing A-share T+1, limit-up/down tradability, and fees—to validate execution rules without financial or news look-ahead data.
_Avoid_: Portfolio backtest, AI simulation

**Signal**:
An objective, rule-triggered alert (entry zone reached, moving average cross/break, volume anomaly, relief target, trailing drawdown, or stop-loss) surfaced for manual action.
_Avoid_: Trade instruction, auto-order

**Catalyst Brief**:
An AI-synthesized summary combining overnight global markets, macro/current affairs, and sector news that highlights affected pool or holding stocks for human review without auto-altering any Locked Plan.
_Avoid_: News alert, buy/sell rating

**Trade Ledger**:
The authoritative record of manual entries and imported broker execution statements, matched against plans to track real positions, track exposure, and realized PnL.
_Avoid_: Order book, account statement

**Plan Deviation**:
Any recorded execution or manual adjustment that breaks a Locked Plan's rules—including unplanned entries, oversized left-side buys, early full exits at breakeven, or mid-holding track switches from Track B to Track A—logged for post-trade review attribution.
_Avoid_: Mistake, violation
