# 0003. Accept Unplanned Real Executions with Remedy Plans

**Status**: accepted

The `Trade Ledger` accepts all real broker executions—whether entered manually or imported from broker statements—even when no `Locked Plan` existed beforehand or when an exit broke the original plan. Unplanned buys immediately enter active monitoring and prompt the user to create a `Remedy Plan` with a stop-loss, while all rule breaks are tagged as `Plan Deviation` for post-trade attribution.

## Considered Options

- **Reject importing or logging trades without a prior Locked Plan**: Rejected because real-world impulsive trades still need stop-loss protection once the position exists in the broker account.
- **Ignore unplanned trades in monitoring**: Rejected because leaving real holdings unmonitored creates blind spots during drawdowns.

## Consequences

- Ledger truth always mirrors actual broker holdings; plan compliance becomes an auditable metric in review rather than a blocker on accurate bookkeeping.
