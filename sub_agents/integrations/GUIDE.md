## Integrations group guide

Treat every external service as unreliable and potentially permissioned.

- Document contracts, authentication, rate limits, retries, timeouts, and errors.
- Keep writes explicit and approval-gated; prefer read-only investigation first.
- Validate payloads and normalize external data at the boundary.
- Include a local test or mock strategy and a failure-recovery plan.
