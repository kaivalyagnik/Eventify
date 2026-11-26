# Current browser delivery

Use [RUN_BROWSER.md](../RUN_BROWSER.md) for current port 5005 startup, rebuild, testing and troubleshooting instructions. Earlier phase notes below are historical. Android/iOS configuration is excluded.

# Eventify backend setup

## Current local setup

The configured Oracle account connects successfully to Oracle 23.26.2.0.0. The Eventify schema is already initialized. Do not run init-db again for this schema. The browser build is available under ../flutter/build/web. Database credentials stay in .env, which is excluded from version control; never put them in Flutter or chat.

All commands below run from this backend folder unless stated otherwise.

## Dependencies

Python 3.10 is the tested local version. Install dependencies in your chosen Python environment:

```powershell
python -m pip install -r requirements.txt
```

The minimum python-oracledb version is 26.0.1 because this backend uses its Decimal-fetching configuration. The tested installation uses Flask 3.0.3 and python-oracledb 26.0.1. Requirements allow compatible versions within the declared ranges; they are not a fully pinned deployment lock.

## Configuration

For a new environment only, copy .env.example to .env and fill in the three values locally. ORACLE_USER is a dedicated application database user, not an Eventify login. ORACLE_DSN defaults to localhost:1521/FREEPDB1. Environment variables override .env; restart Flask after changes. Values with spaces or equals signs are supported. Surrounding matching quotes are optional. Do not add trailing inline comments to credential values.

Never configure the application with SYS, SYSTEM or another privileged administrator account. A fresh dedicated schema needs permission to connect, create its own tables and sequence, and sufficient tablespace quota. Have the database administrator provision those permissions if necessary.

## Verify the existing schema

```powershell
python check_connection.py
```

This read-only command checks authentication, all table and column names declared in the supplied SQL files, named constraints (enabled and validated), sequence presence and the application lock row. Missing items cause a nonzero exit status. It does not certify every column type, constraint expression, index, privilege or concurrent transaction scenario. It does not consume sequence values or modify data.

## Initialize a new empty schema only

```powershell
python -m flask --app app:create_app init-db
```

This runs 001_core.sql then 002_extensions.sql and inserts the five event categories. It now refuses to run if the schema already has objects. It is not an upgrade or reset command. Oracle schema statements can commit independently: if initialization fails partway through, do not rerun it blindly or delete existing tables. Inspect the error and partial schema first. No migration or destructive reset is needed for the current Phase 2 changes.

## Create the initial app administrator

If no app administrator has been created:

```powershell
python -m flask --app app:create_app create-admin
```

Enter email, name and an 8–128 character password at the prompts. Password input is hidden. Use the separate Admin login in the app. Public registration accepts only attendee or organizer roles; it cannot create an admin. Database and app credentials are separate.

## Enable password reset email

For an existing database, run the additive migration once:

```powershell
python -m flask --app app:create_app migrate-password-resets
```

Fresh databases get the table automatically during initialization. Set `SMTP_HOST`, `SMTP_PORT` (defaults to 587), `SMTP_FROM`, and the provider's `SMTP_USER` and `SMTP_PASSWORD` when authentication is required. Configure these values in the backend's local `.env` or process environment, then restart Flask. The SMTP server must support STARTTLS.

Users can request a code from **Forgot password?** on the sign-in screen. Reset codes expire after 15 minutes, are stored as hashes, and can be used once. An account can request a new code every two minutes. Resetting a password signs the user out of all sessions.

## Run locally in the browser

```powershell
python -m flask --app app:create_app run --host 127.0.0.1 --port 5001
```

Keep that terminal open and visit http://127.0.0.1:5001/. Stop and restart an existing server after Python changes; this command does not enable automatic reload. Use Ctrl+C in its terminal to stop it.

- /api/health: Flask process is responding; no database check.
- /api/ready: database connection and basic application tables/lock are accessible; no records changed.
- /api/screens/discover: actual discovery workflow. It can perform housekeeping, such as expiring reservations, so it is not a strictly read-only database diagnostic.

The existing browser build uses /api at the same origin. Rebuild Flutter only when Dart/web source changes. No Android, Java or iOS setup is required for this mode.

## Background processing

For expiration, waitlist and test payment/refund processing even when no one is browsing, run in a separate terminal:

```powershell
python worker.py
```

This updates application records every ten seconds. Stop it with Ctrl+C. No payment gateway or real money transfer is involved. The application lock serializes updates; a missing lock row now stops processing instead of silently allowing unlocked changes.

## Checks and security scope

```powershell
python -m unittest discover -s tests -v
```

Automated workflow tests use an isolated SQLite adapter. Live Phase 2 checks were read-only. Eventify uses server-side sessions. Flask issues a random opaque bearer token and checks its hash, expiry, and account status in Oracle on each authenticated request. Sessions expire after eight hours. Logout revokes the current session, and password changes and account suspension revoke all sessions for that account. Flutter keeps the token in memory, so refreshing the browser requires signing in again. API responses use Cache-Control: no-store.

Authorization runs in Flask. Guests can browse public events. Attendees can access their own bookings, passes, receipts, and calendar exports. Event owners can manage their events and team membership. Accepted co-organizers receive only the permissions granted for that event: edit, tickets, check-in, or team. Administrators can use moderation and booking review screens. Reviewing another user's booking grants access to its status and payment information. The user's pass and exports require ownership.

This is a local development foundation, not a public production deployment. Internet deployment still needs HTTPS, production hosting, persistent abuse/rate controls, monitoring and a complete concurrency/security review. No live accounts were created or changed by the Phase 2 tests.

## Browsing and account behavior

Guests can browse published events and their details. Saving, joining a waitlist and checkout require login. Saved events, waitlists and profiles are scoped to the authenticated account; IDs supplied by a client cannot choose another profile to update. Search and city filters remain temporary UI state and are cleared when switching from guest mode to an account or signing out. They are not persisted to Oracle.

Date of birth is optional under the existing schema. When supplied it must be a valid date, on or after 01/01/1900 (matching the existing picker), and at least 18 years before today's date in India. Future dates and underage birthdays are rejected by the server. Date display remains dd/mm/yyyy. Updating reminders preserves other stored preferences.

Attendees cannot enter organizer or admin workspaces. Organizers and admins retain public browsing access. Full organizer publishing and booking lifecycle validation continues in the subsequent phases.

## Organizer workflow (Phase 4)

1. Create an Organizer account and sign in. The organizer workspace shows its verification status.
2. Open Venues and add the venue's name, address, city, state and capacity. That city becomes available in the Discover city dropdown.
3. Ask the app administrator to verify the organizer through Admin control center > Organizers.
4. Create an event with an active category and venue. Booking opening is calculated from the category's ideal window, or the earliest future time when the ideal opening has already passed. The category minimum must still be satisfied. Closing is always 24 hours before the event starts.
5. Open the event's Tickets and discounts screen and add at least one active ticket type. Total allocations cannot exceed venue capacity; sales dates must fit within the event booking window.
6. Submit for approval. The admin reviews it in Admin control center > Events. Published events that have not ended appear in Discover; drafts and pending events do not.

Admin approval may occur after the previously saved opening time without forcing that historical date into the future. Both submission and approval recheck category activity, capacity, active ticket types and sales windows. If the event is rescheduled, update affected ticket windows before resubmitting. Rejected-event feedback is visible in the management screen; saving corrections clears the old rejection/review fields and returns it to draft.

Cancelled, completed and ongoing events cannot be reopened by editing their details or ticket tiers. Organizers cannot book their own event; they can book other organizers' eligible events. Ticket allocation cannot be reduced below sold, reserved or offered inventory.

Venues are shared records in the normalized schema and have no organizer-owner column. Organizers can create/select venues; editing existing shared venues remains admin-only. Admin edits preserve stored coordinates and cannot reduce capacity below existing allocations. No schema migration or fabricated live events were added in Phase 4.

## Sample records for local previews

The preview dataset has been loaded into the configured Oracle schema. It includes ten cities, eighteen events across lifecycle states, thirty-six ticket types, fourteen bookings, test payments, refund review examples, offers, saved events, waitlists, notifications, a review, check-ins and team invitations. Eleven published upcoming events are visible in Discover at insertion time. Other events populate organizer/admin/history screens.

Account credentials are in PREVIEW_ACCESS.local.md in this folder. That file is ignored by version control. Maya is the main attendee; Nisha is the main organizer; Rohan is a second organizer; Aditi is a team member; Vikram awaits organizer verification. Existing app administrator credentials were retained. All preview emails use the reserved .test domain. No messages were sent or real money moved.

To safely rerun the seed:

```powershell
python seed_preview.py
```

It acquires the application lock and creates all rows in one transaction, using an audit marker for idempotency. An existing marker causes a no-op: it does not reset passwords, replenish tickets, change dates or restore modified previews. Existing non-preview records are preserved. Dates are relative to the first seed run. Pending bookings and offers expire normally, and events eventually become past events. A worker or browsing can advance those states; this is expected behavior.

To perform read-only checks of populated screen data:

```powershell
python verify_preview.py
```

The seeding work also corrected Oracle-native JSON decoding and removed DISTINCT-on-CLOB from the organizer list query. Restart any older Flask/worker process to load those fixes. No Flutter rebuild is needed. Sample rows make screens available to preview; they do not mean all later phases are complete.

## Event covers and confirmation interface

Category cover photos are bundled in backend/media/events and served locally at /media/events/. Event-specific Image URL values take precedence; otherwise a cover is selected by category. Discover, saved events, organizer event lists and event details display covers. Image failures show a Material event icon. Photo sources and license reference are recorded in media/events/SOURCES.md.

The booking-result dropdown was removed. After policy acceptance, Confirm booking uses the existing local confirmation flow with a server-selected successful result. No gateway, card collection or real transfer was added. Simulation disclosures were removed from interface copy at the user's request; existing database/audit records remain intact. Legacy stored messages are cleaned only for display. Internal test actions remain available to automated tests.

The rebuilt app was verified at http://127.0.0.1:5002/ because port 5001 was still returning an older server instance. Run the updated backend with --port 5002 to use that preview address. Existing user/account data is shared because both point to the same Oracle schema.
