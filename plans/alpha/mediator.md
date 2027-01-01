Trusted boundary
- F10 API access is an injected provider callable. The mediator does not call the external API directly.

Accounting and callbacks
- Accounting uses integer microusd. Worst-case tariff is reserved. Actual cost is settled.
- Required trusted callbacks are the authority, receipt verifier and provider call. Authority runs before reservation and again afterward. A denied second check raises permission error after reservation, so recovery depends on budget handling and reconciliation.

Receipts and recovery
- Invocation requires a receipt token and settle-retired operation. Reconciliation verifies request, receipt, actual microusd and evidence through the receipt verifier before settlement.

Limits
- No live tests are present. No real API integration is demonstrated. This describes the trusted adapter boundary and accounting structure only.

## G10 evidence

At revision e7d3d64 on local macOS arm64, Python 3.15.2, explicit `--offline` gave `proof=false` on 3.9 and 3.15. Then exactly one live call ran. Captured `{"mode":"live","ok":true,"proof":true,"cost_nanodollars":3297,"f05":true}`. Dispatch used OpenRouter Baidu and exact model deepseek/deepseek-v4.1-flash-1214. Integration independently verified one central ledger charged entry of 3297 nanodollars with a nonempty receipt, rounded up to 4 microusd for F05, ceiling 335544320 nanodollars.

The drop point was the local response after dispatcher settlement. Stages covered precheck, denial checks, single egress, held reservation, reopen, central ledger verification, wrong evidence and wrong amount rejection, one settlement, identical reconcile, replay and different prompt blocking, balance checks. Scope is one synthetic request. Local dispatcher and spend-ledger integrity are assumed.
