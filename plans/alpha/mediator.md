Trusted boundary
- F10 API access is an injected provider callable. The mediator does not call the external API directly.

Accounting and callbacks
- Accounting uses integer microusd. Worst-case tariff is reserved. Actual cost is settled.
- Required trusted callbacks are the authority, receipt verifier and provider call. Authority runs before reservation and again afterward. A denied second check raises permission error after reservation, so recovery depends on budget handling and reconciliation.

Receipts and recovery
- Invocation requires a receipt token and settle-retired operation. Reconciliation verifies request, receipt, actual microusd and evidence through the receipt verifier before settlement.

Limits
- No live tests are present. No real API integration is demonstrated. This describes the trusted adapter boundary and accounting structure only.
