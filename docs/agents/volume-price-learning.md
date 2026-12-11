# Volume-Price & K-Line Pattern Learning

Standard analytical discipline for `ashare-copilot` agents when evaluating stocks, reviewing executions, and iteratively refining trading patterns.

## Mandatory Analysis Before Judging Any Trade

Never judge an entry, exit, holding, or `Plan Deviation` solely from single-day quotes, moving-average snapshots, or static plan text. Always combine all four layers:

1. **Recent Daily K-Line Structure (20–30 Bars)**
   - Inspect the actual daily OHLCV sequence rather than summary indicators alone.
   - Classify the stock's current structural phase:
     - **Base / Accumulation**: rising swing lows, repeated support tests with shrinking volume, and tightening range beneath a resistance shelf.
     - **Breakout / Main Uptrend**: volume expansion through resistance, healthy low-volume pullbacks holding prior breakout zones or moving averages.
     - **High-Turnover Divergence / Ebb**: long upper wicks on climax volume, failed breakouts, or cascading breaks below MA5/MA10.
     - **Downtrend / Breakdown**: lower highs and lower lows under falling MA20 with expanding sell volume.

2. **Stock-Specific Volume-Price Baseline**
   - Evaluate volume and turnover **relative to the stock's own recent 20–30 day distribution and float size** (e.g., pullback floor volume vs. breakout expansion multiple), never with arbitrary absolute turnover cutoffs across different market-cap tiers.
   - Track the volume-price pairing explicitly:
     - Shrinking volume on pullbacks into prior lows -> drying selling pressure.
     - Moderate-to-strong expansion with strong close (e.g., full-bodied candle near highs) -> active demand entering.
     - Expanding volume with stagnant/falling close -> distribution or overhead supply.

3. **Global, Cross-Market & Domestic Sentiment Context**
   - Synthesize overnight global indices, sector benchmarks, commodities/FX, Hong Kong / A-share relative strength, market breadth (advancers vs. decliners, total turnover), sector capital flows, and policy catalysts.
   - Explicitly distinguish **external shock / sentiment overselling** (e.g., overseas plunge met with resilient domestic breadth and shrinking stock sell volume at prior support) from **intrinsic trend breakdown**.

4. **Guardrails Calibrated to Market Reality**
   - Always honor `Locked Plan` risk boundaries (`Track A` / `Track B` isolation, stop-loss floors, cash cushion) and log real `Plan Deviation` events faithfully.
   - When real K-line and volume-price evidence shows a plan threshold was miscalibrated (e.g., an unrealistic volume threshold for a small-cap stock), flag it explicitly and propose a structured `Strategy Draft` / `revise_plan` rather than mechanically enforcing a stale parameter.

## Continuous Pattern-Learning Loop

Use project progress and live trade reviews to steadily build a repeatable, evidence-backed trading methodology:

1. **Extract Patterns in Every Review**: In `Trade Ledger` reviews (`save_trade_review`) and post-mortems (`save_ai_analysis`), record the exact K-line phase, volume-price signature, and market regime behind both successful and failed trades.
2. **Verify Before Codifying**: Turn recurring hypotheses (e.g., rising-low base breakout, external-shock double-low oversold rebound, high-turnover ebb exit) into explicit rules and test them with `Single-Stock Backtest` (`run_stock_backtest`) across multiple market phases.
3. **Graduate to Reusable Templates**: Promote validated, repeatable setups into `strategy_templates` (`upsert_strategy_template`) and refine existing templates when new live evidence exposes edge cases.
4. **Keep Private Records Local**: Keep all personal holdings, account capital, broker fills, and trade journals inside gitignored local storage (`data/`). Only store general methodology and reusable rules in tracked repository docs.
