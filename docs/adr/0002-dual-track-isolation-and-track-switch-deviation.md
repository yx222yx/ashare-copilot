# 0002. Dual-Track Isolation and Track-Switch Deviation Logging

**Status**: accepted

Stocks are managed in two separated tracks (`Track A` primary swing vs `Track B` mainline momentum) with independent views, quotas, and review metrics, and a stock belongs to only one track at a time. Mid-holding track switches (such as reclassifying a losing `Track B` trade into `Track A`) are allowed manually when genuinely justified, but must be recorded as a `Plan Deviation` event for review statistics.

## Considered Options

- **Hard prohibition on track switching while holding**: Rejected as overly rigid when a genuine mainline leader evolves into a sustained fundamental trend.
- **Silent track editing or unified single pool**: Rejected because silently converting short-term losses into "long-term holds" masks the user's primary behavioral failure mode.

## Consequences

- Every position and plan belongs to exactly one track at any point in time; changing track mid-holding requires an explicit reason and generates an immutable deviation record.
