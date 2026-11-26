# Eventify implementation progress



Updated: 13 November 2026



## Scope and working agreement



Android and iOS Flutter application using standard Material widgets, Flask APIs and Oracle AI Database 26ai Free. Preserve the normalized database and agreed Eventify workflows. No payment gateway: payment and refund outcomes are test records, not transfers of money. Live Oracle read-only checks are authorized and passed in Phase 2. Current delivery is browser-first on Windows; native Android/iOS setup is deferred.



Work one phase at a time. Review existing implementation before adding features. Each phase ends with relevant checks, a concise result and an updated checklist. Existing code does not imply a feature has passed end-to-end validation. Do not regenerate the whole application for a targeted change.



## Phase checklist



- [x] 1. Baseline review and Flutter stabilization

- [x] 2. Oracle/Flask foundation: schema compatibility, configuration, dependencies, authentication and setup instructions

- [x] 3. Browsing and accounts: guest restrictions, account isolation, roles, profile and minimum age

- [x] 4. Organizer workflows: venues, events, schedules, ticket inventory and own-event booking restrictions

- [x] 5. Booking lifecycle: attendee details, mandatory policies, test payments, expiry, cancellation of unpaid bookings and confirmation-only exports

- [x] 6. Discounts: limits, eligibility, apply/remove, ownership and concurrent usage

- [x] 7. Cancellation/refunds: policy boundaries, frozen amounts, idempotency and admin self-review protection

- [x] 8. Supporting features: waitlists, notifications, teams, check-in, tickets and reviews

- [x] 9. Admin: moderation, users, discount oversight and readable audit history

- [x] 10. Browser integration and delivery: regression checks and setup instructions; Android/iOS configuration excluded by user



## Phase 1 completed



Reviewed the Flutter source, generated platform scaffolding, Flask modules, SQL files and existing tests. The original website under outputs was not modified.



Resolved Flutter dependencies in the workspace-local package cache. Missing compatible packages were xml 7.0.1, archive 4.5.0 and posix 6.0.2. Their downloads were checked against pub.dev archive SHA-256 values. Offline dependency resolution completed successfully and generated pubspec.lock. The lock was generated offline; hosted package checksum metadata is not present for all cached packages. Normal online dependency resolution should be checked before release.



Removed an unused Dart import. Replaced the generated counter-app test with two Eventify tests using HTTP test responses. Excluded local tool state from version control. Replaced the generated Flutter README with project-specific instructions.



### Validation



- Toolchain used: Flutter 3.44.8, Dart 3.12.2.

- Dart static analysis: exit 0, no issues found.

- Flutter widget tests: exit 0, 2 passed (guest discovery without credentials; request failure followed by successful retry).

- Backend unit tests: exit 0, 12 passed. Coverage includes guest/ownership, discounts, inventory/waitlist, test payment idempotency, cancellation/refunds, screens, age, allocation, money and schedule rules.

- Backend tests use a SQLite-based Oracle adapter. They do not verify Oracle SQL compatibility, real Oracle locking or concurrent transactions.

- No live Oracle connection, Android build, iOS build or device test was performed.

- Flutter emitted an SDK Git metadata refresh permission warning, but widget tests subsequently completed successfully. No SDK Git permissions were broadened.



### Remaining review items



These items are carried forward, not fixed or certified by Phase 1:



- Phase 2: check the supported oracledb version against Store's use of fetch_decimals; review schema initialization and extension compatibility without touching a live database.

- Phase 3/10: Android main manifest needs a network-permission review; confirm device API addresses and development HTTP configuration.

- Phase 5: periodic booking-screen refresh recreates forms; verify that unsaved attendee input survives refresh before declaring checkout complete.

- Phase 4/7: review event rescheduling against ticket sales windows and refund policy snapshots.

- Phase 8: verify that check-in-only co-organizers can reach permitted screens without requiring event-edit permission.

- Phase 8/10: review iOS camera permission descriptions and device scanner behavior.

- Phase 10: receipt printing loads a font remotely; test unavailable-network behavior and native sharing/printing/calendar exports.

- Phase 10: run dependency resolution with online verification and actual native builds on suitable hosts; iOS validation requires macOS tooling.



## Next bounded task



Phases 1–10 are complete for the agreed browser-first scope. Android/Java/iOS configuration is excluded. Further changes should be separately requested.



## Additional live/device checks requested after Phase 1



The user authorized live Oracle connection and device checks, replacing the earlier instruction to skip live connection testing.



- Oracle listener at localhost:1521: TCP connection succeeded. This does not establish database authentication or schema readiness.

- Created backend/.env from .env.example without overwriting existing configuration. Credentials remain placeholders pending the user's local entry.

- Added backend/check_connection.py: reads local configuration without printing secrets, performs SELECT 1 FROM dual and a baseline table-presence check, and does not mutate the database. Current result: NOT CONFIGURED.

- Android debug APK build attempted: blocked because JAVA_HOME references a missing JDK directory. No alternative Java executable was found in the searched installation locations. No APK produced.

- Android device detection attempted: adb cannot create/access C:/Users/kaiva/.android despite the session permission grant. Connected-device inventory is therefore unverified.

- Emulator listing returned no AVD names; no emulator was started.

- iOS build/device testing was not performed: this Windows host cannot run Xcode or an iOS simulator.



Next: after the user configures .env, run python backend/check_connection.py. Android requires a working JDK and accessible Android settings before native testing can continue. iOS requires a Mac with Xcode and an available simulator/device. No claim of all-device test coverage is made.



### Oracle connection result after local configuration



11 November 2026: authenticated successfully using backend/.env. SELECT 1 FROM dual passed; Oracle reported version 23.26.2.0.0. Read-only baseline table lookup found these expected tables absent from the connected user's schema: APP_LOCK, AUTH_SESSIONS, BOOKINGS, EVENTS, PAYMENTS, REFUNDS, TICKETS and USERS. This verifies connectivity and credentials, but application/database integration tests cannot pass until the intended Eventify schema is initialized or the configuration points to the schema containing those tables. No database records or schema objects were changed. Android and iOS blockers remain as recorded above.



## Browser-first launch completed



11 November 2026: user selected browser on Windows and explicitly deferred Android/Java/iOS setup. Added Flutter web/index.html and Flask static-file serving of flutter/build/web at /. Unknown API routes continue to return 404. Built successfully with API_BASE_URL=/api and local renderer resources. Existing 12 backend tests passed. Started the updated backend on 127.0.0.1:5001 to avoid disrupting the user's existing port-5000 server. Browser verification showed Discover events, search, city selection and No records to show, confirming the discovery screen loaded from the backend. This is a launch smoke check, not complete workflow verification. A build warning about an unavailable Cupertino icon font remains for later UI coverage review. Native platform setups were not modified.





## Phase 2 completed — 12 November 2026



Scope: local Oracle/Flask foundation. Browser-first operation retained; native platform setup remains deferred.



Changes:

- Shared .env loader with explicit environment precedence, matching-quote handling and no process-environment mutation.

- Oracle driver minimum updated to the tested 26.0.1 used by Decimal fetching; connection and pool-wait timeouts added, pool initialization protected across threads.

- init-db refuses any nonempty schema before executing setup statements. Existing SQL/schema/data left unchanged.

- Transactions fail closed if the application lock row is missing.

- Strict boolean validation of admin login selection and password input length; private API responses marked no-store.

- Added /api/ready for a read-only connection/basic-table check, separate from process-only /api/health.

- Expanded check_connection.py to inspect all expected table/column names, named constraints, sequences and the lock row, with failure exit codes.

- Added backend/README.md with configuration, initialization, administrator creation, browser launch, worker and diagnostic instructions.



Validation:

- 21 automated tests passed: 12 existing and 9 new foundation/authentication tests. Includes registration role restriction, separate admin login, password/session hashing, malformed input, suspended accounts, logout, session expiry, password-change revocation, response caching, missing-lock refusal, configuration precedence and initialization safeguards.

- Live Oracle read-only schema check passed on 23.26.2.0.0.

- Live Decimal bind/fetch check passed for NUMBER(12,2).

- Fresh Flask app checks for /api/health, /api/ready and the browser root passed.

- No live user records, schema objects or credentials were changed. Authentication mutation tests use the isolated SQLite adapter.



Limits: schema diagnostics verify presence and named constraint status, not complete expression/type equivalence; full Oracle transaction/concurrency workflows remain for later phases. Public production deployment still needs hosting, HTTPS, persistent abuse controls and operational review. Restart any already-running Flask process to load these Python changes. Flutter rebuild is unnecessary for this phase.





## Phase 3 — browsing and accounts



12 November 2026. Fixed profile updates overwriting unrelated preferences; reminder input now requires a boolean. Profile identity changes are audited. Date-of-birth validation rejects invalid types with a validation error, enforces the existing picker lower bound of 1900 and preserves the 18-year minimum using India dates. DOB remains optional per the schema. New wishlist entries cannot target private drafts by guessing their IDs.



Flutter resets now cancel polling and invalidate pending loads when account state changes. A login response received after leaving the login page cannot silently sign the user in. Search/city state is transient and cleared on login/logout; no schema changes were introduced.



Validation: 29 backend tests passed (8 new account/browsing/age cases); 5 Flutter widget tests passed (the initial four-test run plus the added targeted guest-search/login test); static analysis passed before the final test addition. Tests cover guest gates, saved/waitlist ownership, profile ownership, reminder preservation, private draft access, role gates, DOB boundaries/leap years, cancelled login and clearing guest search before authenticated saves. Mutating tests use an isolated database adapter; no live account data was changed. Browser rebuild outcome recorded below.



Native platform setup remains untouched. Restart Flask and refresh the browser to load changes. No database initialization or migration is required.


Phase 3 browser rebuild: succeeded using API_BASE_URL=/api and local renderer resources. Existing Cupertino-font warning remains for later UI coverage; it did not prevent compilation. Phase 3 is complete.



## Phase 4 completed - 12 November 2026

Reviewed venue creation, event drafts, verification, ticket allocations, submission, moderation and public discovery.

Fixes: saved opening dates may be in the past during submission/moderation; new opening dates still cannot be backdated. Submission and approval recheck active category, active ticket types, capacity, sales windows and closing 24 hours before start. Rescheduled events with stale ticket windows require correction before submission. Rejected-event corrections clear old review fields. Cancelled/completed/ongoing event edits and ticket-tier changes are blocked. Unknown tier/venue IDs are rejected. Admin venue edits preserve coordinates and cannot reduce capacity below allocations.

Server-driven screens show verification status and review feedback; an event editor without venues links to venue creation. Shared-venue edits remain admin-only because VENUES has no organizer ownership column. The backend guide documents the organizer-to-discovery workflow.

Validation: full 37-test run passed; 2 subsequently added targeted tests passed, giving 39 passing tests across the two runs, with 10 new tests in Phase 4. Coverage includes venue/event/ticket creation through publication and city discovery, approval after opening time, verification, active tiers, rescheduling, capacity, inventory, ownership, own-event booking, rejection correction, terminal event protection, category defaults/minima and coordinate preservation. These workflow tests use the isolated SQLite adapter. No live events/accounts or schema objects were added or modified. Live Oracle workflow/concurrency integration remains for later verification.

No Dart changes, Flutter rebuild or native setup changes were needed. Restart Flask and any running worker, then refresh the browser. Phase 5 has not started.

## Preview dataset loaded - 12 November 2026

User explicitly requested sample records now, outside the sequential phase plan. Added seed_preview.py and verify_preview.py. Applied a single committed Oracle transaction containing 6 new users/attendees, 4 organizers, 10 venues, 18 events, 36 ticket types, 7 discounts, 14 bookings/terms, 16 tickets/holders, 13 test payments/requests, 6 refunds/bases, 4 waitlists, 4 wishlists, 3 team assignments, 7 notifications, 2 check-ins, 1 review, a waitlist claim, an admin discount control and audit entries. Existing administrator reused; password unchanged. Existing categories reused with singular/plural name matching. Existing records were not overwritten. Credentials stored only in ignored backend/PREVIEW_ACCESS.local.md.

The first insertion attempt rolled back because live categories use singular names; no partial seed was retained. After adapting category lookup, insertion succeeded. Rerun verified the audit-marker no-op without duplicate records. Live screen validation: 101 screen documents generated successfully from Oracle; Discover contained 11 published future events and 10 cities.

Live populated data exposed native JSON values already decoded by the Oracle driver and a DISTINCT query comparing CLOB columns. Store now parses only string/byte JSON; organizer query uses EXISTS rather than DISTINCT. All 42 backend tests passed after fixes, including seed idempotency, collision protection and JSON regression coverage. No native platform changes or schema migration. Phase 5 and subsequent feature validation remain pending.

## Category covers and checkout copy update

Added five locally served category photos, custom-image precedence and Flutter image rendering with failure fallback. Removed test-record/no-money disclaimers from screen copy and display of legacy messages without modifying stored audit history. Replaced result dropdown with Confirm booking and a server-controlled success outcome; policy, authentication, ownership and idempotency checks remain enforced. No payment gateway was introduced.

Validation: 45 backend tests passed; Dart analysis clean; Flutter web release build succeeded. New tests cover all five image routes, category/custom covers, unsafe traversal rejection, no result picker, mandatory policy acceptance and repeated-confirmation idempotency. Browser screenshot verified photo covers in Discover. Started updated server on port 5002 after port 5001 continued serving older responses. No database migration or account changes. Phase 5 remains pending.


## Phase 5 completed - 13 November 2026

Scope: booking lifecycle in the browser-first Flutter application. No payment gateway or native platform setup changes.

Fixed checkout polling replacing attendee forms every five seconds. Quiet refreshes now preserve form state; navigation and explicit reloads reset it. Confirmation submits the current attendee fields and validates/saves them in the same database transaction as confirmation. Invalid details roll back the entire operation. Policy acceptance is checked against both the event start and current policy version. Kept the browser-safe random request identifier fix.

Validation before the usage-limit interruption: all 53 backend tests and all 6 Flutter widget tests passed; Dart analysis reported no issues. Eight new backend cases cover atomic holder updates, policy acceptance/version/rescheduling, receipt/pass/calendar authorization, expiry and inventory release, declined/delayed confirmation, unpaid cancellation visibility, booking-close limits and free bookings. The new Flutter test checks that polling preserves edits and confirmation submits them. Existing tests retain duplicate-confirmation protection. Mutation tests use the isolated SQLite adapter, not the live Oracle database.

After resuming: verified the generated browser bundle includes the Phase 5 changes and the RangeError fix. Restarted Flask on port 5002. Live HTTP checks of the browser root, health, Oracle readiness and served browser bundle passed. The previous read-only Oracle table/constraint check also passed. No schema migration is needed. Real Oracle concurrent booking transactions and native export behavior remain integration-phase checks; native Android/iOS setup is still deferred.

Phase 6 has not started. Refresh the browser to load the updated application. Restart any separately running worker to load the updated backend code.


## Phase 5 Oracle confirmation correction - 13 November 2026

Reproduced ORA-00001 on UQ_PAYMENTS_GATEWAY_TRANSACTION: Oracle treats repeated (TEST_ONLY, NULL) composite unique keys as duplicates, unlike the SQLite adapter. Each new simulated payment now receives a unique non-null pending transaction identifier; successful settlement retains its existing final identifier. No constraint removal or schema migration. Confirmed booking screens now explicitly say Booking confirmed and retain View ticket actions.

Validation: 11 targeted backend tests passed, including non-null/distinct identifiers for failed and processing attempts. Live Oracle reservation, policy acceptance, successful confirmation, valid ticket/QR issuance and idempotent retry passed in a transaction that was rolled back. Diagnostic records were not retained; Oracle sequence values were consumed. Restarted the local Flask app on port 5002.

Follow-up: port 5002 continued serving an older backend (verified through the authenticated confirmed-booking screen). Started the corrected backend on port 5003 and verified Oracle readiness, the Booking confirmed title, and ticket actions through HTTP. Use http://127.0.0.1:5003/; refreshing port 5002 does not update its existing server process.


## Phase 6 completed - 13 November 2026

Reviewed discounts across organizer creation/edit/removal, attendee eligibility/apply/removal, and admin restrictions. Fixed unknown edit IDs, strict boolean settings, terminal-event edits, event-specific validity dates outside booking windows, and code length validation after uppercasing. Offer scope cannot change once referenced by any booking; unused scope changes require the owner. Same-code reapplication preserves the reserved amount instead of silently repricing it. Processing payment reservations count toward limits even after their nominal expiry until settlement/release. Checkout clearly names the applied discount and retains removal; already-applied offers are not offered again.

Existing commercial behavior retained: removing/deactivating an offer blocks new applications but honors amounts already reserved. Removing an attendee discount releases its usage slot; applying again uses current terms. Admin restriction removal leaves the code inactive until the organizer explicitly activates it. Minimum booking is at least the cheapest active ticket in scope. Discount amounts are capped at subtotal and any configured maximum.

Validation: all 66 backend tests passed, including 13 new discount cases. Live Oracle create/apply/remove, one-use reservation exclusion, payment confirmation, and idempotent usage counting passed inside a rolled-back transaction. A second Oracle connection was rejected with ORA-00054 while the first held APP_LOCK, verifying the serialization mechanism used by API transactions; this is not a load/stress test. Diagnostic offers and bookings were rolled back; sequence values were consumed. No schema changes or Flutter source/build changes were necessary.

Delivery: port 5003 still served an older process despite attempted restart. Started port 5004 and verified the new discount rules through authenticated HTTP plus Oracle readiness. Use http://127.0.0.1:5004/. Restart any separately running worker to load updated service code. Phase 7 has not started.


## Phase 7 completed - 13 November 2026

Reviewed cancellation/refund boundaries (7 days inclusive 100%, 3 days inclusive 75%, 24 hours inclusive 50%, below 24 hours 0%), frozen discounted paid shares, review transitions, duplicate handling and single-admin self-review protection. Approval reasons are now retained in a separate audit record alongside the state change. Missing calculation basis returns a validation error. Malformed ticket selections are rejected. A later zero-refund cancellation preserves existing partial-refund status. Organizer event cancellation refunds only remaining VALID tickets, matching the published policy; USED tickets are preserved.

Refund settlement now checks the successful source payment, ticket/booking association, cancelled ticket status, frozen paid share against its holder, supported policy version, amount, payment total cap and attempt-count bounds. Inconsistent records enter ESCALATED with an audit entry instead of completing. Admin own-refund manual review remains forbidden; automatic retries preserve original values. Added a plain-language refund-review rules card.

Validation: full 80-test backend suite passed, including 14 new refund tests. Live Oracle tests covered discounted policy calculation at 75%, frozen amounts, manual approval, automatic admin refund, self-review rejection and repeat settlement. All diagnostic booking/refund changes were rolled back; sequence values were consumed. These checks do not simulate a real payment gateway; none is configured. No schema migration or Flutter changes were required.

Delivery: started source-reloading development server on port 5005 (debugger disabled). Verified health revision phase-7-refunds, live Oracle readiness and browser root through HTTP. Use http://127.0.0.1:5005/. Restart any separately running worker to load the updated refund code. Earlier server addresses may still run old code. Phase 8 has not started.


## Phase 8 completed - 13 November 2026

Reviewed waitlists, in-app notifications, co-organizer invitations and permissions, ticket passes, check-in and attendee reviews. Check-in-only/ticket-only/team-only accepted members can now open their event workspace; controls follow their assigned permissions and members without edit access do not receive the financial/attendee overview. Protected screens/actions still independently authorize access. Invitation permission values must be booleans, and invitees must have active accounts.

Waitlist processing now closes unclaimed entries for disabled tiers, terminal/postponed events and expired sales/booking windows, instead of making unusable offers or leaving stale entries. Existing claims remain governed by reservation expiry. Offers are not issued to inactive accounts. Notification read timestamps are idempotent. Review screens now enforce event completion and checked-in attendance before rendering, matching submission validation.

Validation: all 89 backend tests passed, including nine supporting-feature cases. Tests cover offer claim/fulfillment once only, expiry/inventory release, disabled-tier/event cancellation, leave/ownership, notification isolation, restricted team navigation and revocation, boolean permissions, ticket-pass ownership, check-in timing/duplicates, and review eligibility/rating/update. Live Oracle workflow passed: temporary event/team, waitlist release/offer/claim, confirmed ticket, QR-token check-in, post-event review and permission revocation. All diagnostic records were rolled back; sequence values were consumed.

No schema migration or Flutter changes were needed. The source-reloading app on port 5005 automatically loaded revision phase-8-supporting; live HTTP revision and Oracle readiness checks passed. Use http://127.0.0.1:5005/. Restart a separately running worker to load these changes. QR-token validation was tested; physical camera scanning and native Android/iOS device checks remain deferred. Notifications remain in-app; no email delivery service was added. Phase 9 has not started.


## Phase 9 completed - 13 November 2026

Reviewed admin screens/actions, user suspension/reactivation, organizer verification, event moderation, categories, discount restrictions and audit rendering. Unknown user/category edit IDs now return validation/not-found responses. Verification and event publication require an active organizer account. Organizer rejection requires a reason, retained in an audit entry and delivered through an in-app notification. Category active values must be booleans. Existing self-status protection, session revocation, category cycle checks and mandatory discount moderation reasons remain enforced.

Discount audit cards now explicitly identify the offer code even when the change only affects a restriction or usage limit. Stored ISO timestamps render in dd/mm/yyyy with IST; nested permissions render readable Yes/No changes. Audit UI remains read-only and password hashes are omitted. Restriction removal does not silently reactivate offers.

Validation: all 98 backend tests passed, including nine new admin tests covering screen/action authorization, session revocation, reactivation requiring a new login, moderation reasons, suspended-organizer guards, invalid IDs/flags/category cycles, discount audit filtering/readability and read-only audit access. Live Oracle event approval, organizer rejection, suspension guard, discount deactivation/restriction removal and readable audit checks passed. All diagnostic changes were rolled back; sequence values were consumed. No schema or Flutter changes were needed.

Delivery: source-reloading server on port 5005 serves revision phase-9-admin; live HTTP revision and Oracle readiness checks passed. Refresh http://127.0.0.1:5005/. Restart a separately running worker to load updated backend logic. Native device/camera checks and broader integration remain for Phase 10 subject to the user's browser-first/deferred-native instructions. Phase 10 has not started.


## Phase 10 completed - browser scope

User explicitly excluded Android/iOS configuration. Completed browser regression, dependency verification, local release build, Flask-to-Oracle integration and delivery instructions. No native platform setup changes.

Bundled Noto Sans Regular with its SIL Open Font License for receipt PDF generation, removing the runtime font download. Fixed polling so a tick occurring during a failed request does not permanently stop subsequent booking refreshes. Added receipt PDF generation and failed-request polling regression tests.

Validation: 98 backend tests and 8 Flutter tests passed. Final Dart analysis reported no issues; final web release build succeeded. All 77 locked hosted packages were downloaded for verification against pub.dev archive SHA-256 values, and their archive files matched cached contents; verified hash metadata was restored and offline resolution completed without mismatch warnings. The normal online pub command crashed on this host; the independently verified offline workflow succeeded. Report: dependency-verification.json.

Added backend/verify_integration.py: repeatable Flask-route-to-Oracle checkout/refund integration with request savepoints and an outer rollback. It passed guest/auth/role gates, mandatory terms, holder submission, confirmation retry, ticket/receipt/calendar access, cancellation/refund, audit and logout. Diagnostic records were rolled back; sequence values were consumed. Requires an existing open published event with an active paid tier.

Browser checks verified discovery, category covers, event details and guest-save login gating. A 390x844 browser viewport showed the login form without clipping; the viewport override was reset. The final rebuilt app was reloaded and visually checked. HTTP checks confirmed phase-10-browser on port 5005, Oracle readiness and the bundled font asset. RUN_BROWSER.md provides startup, worker, rebuild, verification and acceptance instructions; both README files link to it.

Known limits: existing Cupertino icon-font build warning remains; checked Material screens render correctly. Physical camera/printer output, every browser's share/download behavior, high-load stress testing and production deployment are not certified. No Android, Java or iOS configuration/testing was included. No payment gateway was introduced. All ten phases are complete within this browser-first scope.

## Relocation completed - 14 November 2026

Verified write/read/delete access to C:\Eventify with a temporary probe. Existing backend, database and Flutter sources were already present. Copied the verified dependency cache and delivery documentation from the former mobile_oracle folder, preserving the originals. Copied Flutter 3.44.8 into C:\Eventify\.tools\flutter because the Downloads SDK lock was not writable in this session. Tool state uses C:\Eventify\.tool-appdata; packages use C:\Eventify\.pub-cache. No global PATH or mobile platform configuration was changed.

Offline dependency resolution succeeded. Regenerated package configuration points to the relocated SDK/cache with no old Documents/Codex or Downloads/flutter roots. Flutter analysis passed with no issues. Release browser build succeeded with API_BASE_URL=/api and --no-web-resources-cdn; output is C:\Eventify\flutter\build\web. Verified the HTML entry point, bootstrap, compiled JavaScript, bundled receipt font and local CanvasKit file exist and are nonempty. The existing Cupertino icon-font warning remains.

Updated RUN_BROWSER.md with relocated paths and writable tool state. Oracle checks, integration checks and the previously passed 98 backend tests were not rerun. Flutter widget tests were not repeated for this relocation. No browser UI session was opened and no server was started during this task.
