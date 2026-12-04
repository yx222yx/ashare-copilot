# 0004. Price-and-Volume-Only Single-Stock Backtesting

**Status**: accepted

The built-in `SingleStockBacktest` engine validates only price and volume execution rules (entry triggers, stop-loss, relief reduction, trailing exit) under A-share T+1, limit-up/down tradability, and fee constraints, without incorporating historical financials or news events.

## Considered Options

- **Include historical financials and news in backtesting**: Rejected because free historical announcement/news timestamps and financial restatement dates introduce severe look-ahead bias and noise.

## Consequences

- Fundamental quality, mainline strength, and catalyst conviction are evaluated in AI conversation; backtesting strictly answers whether the proposed execution rhythm fits the stock's historical price behavior.
