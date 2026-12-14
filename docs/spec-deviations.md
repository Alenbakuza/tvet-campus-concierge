# Deviations from ITS-SAD-CC-001

Places where this build differs from the document, and why. None changes a requirement's outcome.

1. **Slot locking.** The document describes `SELECT ... FOR UPDATE` on the slot row. Slots are computed from rosters
   and are not stored as rows, so booking takes a transaction-scoped advisory lock on the slot key (and one on the
   student), then recomputes availability inside the lock. Double booking is still impossible; this is tested.
2. **Emergency approver roles.** The document requires two approvers but does not name the second role. See
   `decisions.md`.
3. **Source-system adapters.** SIS, finance, funder and student record calls go to fakes with the same port
   signatures. The real adapters depend on the integration hub's API, which is not in the document.
4. **Authorisation.** Policies run in-process (`LocalAuthorizer`) by default. The Cerbos client exists, but the
   policies have not yet been exported to Cerbos YAML.
5. **Object storage.** Files go to a local folder behind the `ObjectStore` port; the S3 adapter is not written.
6. **Student sign-in tokens** are issued by the API (short-lived access token and a refresh token) after the SMS
   one-time code. Staff use OIDC as specified.
7. **Background Sync.** The student app replays its encrypted offline outbox when the browser reports it is back
   online, because the Background Sync API is not available in every browser the College's students use.
