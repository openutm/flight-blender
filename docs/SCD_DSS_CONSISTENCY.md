# SCD: DSS and SQL consistency

**Status: open.** Flight Blender has no atomicity between the DSS and its own database, and no
outbox, reconciliation, compensation or automatic retry for operational intent references.

## Failure modes

The DSS call happens inside the SQL transaction, which commits only after the service returns.

| Case | Result |
|------|--------|
| Create: peer reads between DSS acceptance and SQL commit | `GET /uss/v1/operational_intents/{id}` cannot find a reference the DSS already advertises |
| Create: SQL write or commit fails after DSS acceptance | Orphan DSS reference. The caller gets an error, and a retry creates a second reference because each attempt generates a new entity ID |
| Update: same failure | The DSS has the new version, OVN and state; SQL keeps the old ones |
| Delete (`delete_flight_plan`, `clear_area`): commit fails after DSS deletion | SQL keeps a reference the DSS no longer has; a repeated delete fails at the DSS |
| DSS accepts but the response is lost | Outcome unknown, and the generated entity ID was never stored |

`Depends(async_get_db, scope="function")` in `scd_api.py` only stops the planner from being told of
success before the commit. It closes none of the cases above. In the planning path
(`SCDService`), peers are also notified before the commit; the Celery path notifies after it.

## Why there is no compensating delete

Deleting the DSS reference when a local write fails is not a safe general fix:

- A commit error can be ambiguous: the commit may have succeeded, and the delete would then remove a valid reference.
- The delete can fail too, and a process crash skips it entirely.
- Peers may already have been notified.
- It cannot undo an update, whose previous OVN is no longer valid.
- Withdrawing an off-nominal intent hides it from other airspace users, which is a product decision.

## Proposed work

1. Generate the entity ID in the caller and commit a pending submission row before calling the DSS.
2. Return a defined response from the USS details endpoint while a submission is pending.
3. Commit the DSS result in a second transaction, and send peer notifications only after it.
4. Add an idempotent reconciler that looks up pending rows by entity ID in the DSS, then completes or withdraws them.

Decisions needed: the pending response to peers, the withdrawal policy by state, and the reconciler's
schedule and ownership. This also needs an Alembic migration.

## Related: constraint persistence

`ConstraintsWriter.write_nearby_constraints` also runs after DSS acceptance. From reading the code, it
appears unable to store a peer constraint: it passes `Time` objects to `DateTime` columns, dicts to
`Text` columns and string IDs to UUID lookups, and it assumes the optional `geozone` is present. If so,
any plan near a constraint hits the orphan case. Reproduce it and fix it with its own tests; the
stored `geozone` format needs checking against its readers.
