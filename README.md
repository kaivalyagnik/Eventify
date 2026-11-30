# Eventify

Eventify is an event management and ticketing project built with Flutter, Flask, and Oracle Database. Attendees discover events and book tickets, organizers publish events and run check-in, and administrators oversee accounts, listings, bookings, and refunds.

The documented setup runs Flutter Web and Flask on Windows. Checkout and refunds are simulated. The app records their outcomes in Oracle.

## Features

| Role | Capabilities |
| --- | --- |
| Guest | Browse published events, search by title or description, and filter by city. |
| Attendee | Save events, reserve tickets, apply discounts, accept the cancellation policy, confirm bookings, access QR tickets, print receipts, export calendar files, cancel tickets, and claim waitlist offers. Checked-in attendees can review the event after it ends. |
| Organizer | Create events, select venues, manage ticket tiers and discount codes, submit events for moderation, reschedule or cancel events, delegate access to co-organizers, and scan tickets at check-in. |
| Admin | Verify organizers, moderate events, inspect bookings and payments, review eligible refunds, manage categories and venues, and view audit history. Admin accounts are blocked from booking and joining waitlists. |

## Run locally with PowerShell

You need Python with pip, a Flutter SDK on PATH, and a running Oracle database with a dedicated Eventify schema. The Flutter project declares Dart 3.10 or later within the Dart 3 series.

### 1. Set up the backend

```powershell
Set-Location C:\Eventify\backend
python -m pip install -r requirements.txt
```

For a new configuration, copy `.env.example` to `.env` and set `ORACLE_USER`, `ORACLE_PASSWORD`, and `ORACLE_DSN`. Existing installations can use their current `.env`.

For a **fresh, empty Eventify schema only**, run `python -m flask --app app:create_app init-db`. This applies the two SQL files and creates the initial categories. For an existing schema, go directly to the read-only connection check.

```powershell
python check_connection.py
```

### 2. Build Flutter Web

```powershell
Set-Location C:\Eventify\flutter
flutter pub get
flutter build web --dart-define=API_BASE_URL=/api --no-web-resources-cdn
```

The build goes to `flutter/build/web`. Flask serves that directory and the API from the same origin. If the web build is already present and current, proceed to Flask. See the [Flutter README](flutter/README.md) for the workspace-local SDK and offline cache.

### 3. Start Flask

```powershell
Set-Location C:\Eventify\backend
python -m flask --app app:create_app run --host 127.0.0.1 --port 5020
```

| Address | Purpose |
| --- | --- |
| [http://127.0.0.1:5020/](http://127.0.0.1:5020/) | Flutter Web interface |
| [http://127.0.0.1:5020/api/health](http://127.0.0.1:5020/api/health) | Flask process health |
| [http://127.0.0.1:5020/api/ready](http://127.0.0.1:5020/api/ready) | Basic Oracle and schema readiness |

Keep Flask running in its terminal. Restart it after Python changes, or add `--reload` for development. After Dart changes, rebuild Flutter Web and refresh the browser. If you choose a different Flask port, use that port in the browser and Postman.

### 4. Run background processing if needed

Open a second PowerShell terminal in `C:\Eventify\backend` and run the worker.

```powershell
python worker.py
```

The worker runs a processing cycle every ten seconds so reservations, waitlist offers, and simulated payment or refund state can advance while the app is idle. To run one cycle, use `python -m flask --app app:create_app tick`.

## Source map

| Path | Responsibility |
| --- | --- |
| [flutter/lib/main.dart](flutter/lib/main.dart) | Material interface, HTTP client, navigation, schema-driven forms, QR scanner, receipt PDF, and calendar sharing. |
| [backend/app.py](backend/app.py) | All Flask routes, session handling, connection pool, transaction boundaries, CLI commands, and static web serving. |
| [backend/screens.py](backend/screens.py) | Builds screen responses with titles, cards, buttons, and form fields. |
| [backend/service.py](backend/service.py) | Role and ownership checks, organizer workflows, booking, inventory, checkout, refund processing, and check-in. |
| [backend/rules.py](backend/rules.py) | Shared validation, scheduling, refund percentages, and money allocation. |
| [backend/store.py](backend/store.py) | Executes SQL with bound values, maps Oracle records to Python, and writes audit entries and notifications. |
| [backend/config.py](backend/config.py) | Loads Oracle connection settings from the environment or local configuration. |
| [backend/media/events/](backend/media/events/) | Default event cover images. |
| [database/001_core.sql](database/001_core.sql) | Core accounts, events, ticketing, payments, refunds, and supporting relations. |
| [database/002_extensions.sql](database/002_extensions.sql) | Sessions, event and booking workflow records, the ID sequence, and the application lock. |
| [backend/tests/](backend/tests/) and [flutter/test/](flutter/test/) | Backend rules and API tests, plus Flutter widget and receipt tests. |

### How the layers interact

Flutter requests a screen through `GET /api/screens/<name>`. Flask returns JSON describing the cards, buttons, and forms. Flutter renders the widgets and sends submissions through `POST /api/actions/<name>`. Flask resolves the session, checks permissions and business rules, and reads or writes Oracle through `Store`. It commits successful transactions and rolls back transactions that raise an exception.

For example, `POST /api/actions/reserve` checks inventory, creates a pending booking, and returns a `booking_id`. Flutter then opens `GET /api/screens/booking?id=<booking_id>`. See the [backend API guide](backend/README.md#api-reference) for route details and Postman examples.

## Accounts and permissions

- Guests can browse public events. Saving, joining a waitlist, and booking require sign-in.
- Public registration supports Attendee and Organizer accounts. Organizer registration requires an organization name. An admin verifies the organizer before they can submit events.
- To create an app administrator, run `python -m flask --app app:create_app create-admin` from `backend`. Select **Admin login** in Flutter or send `"admin": true` to the login API.
- Flask verifies passwords with PBKDF2-SHA256 and issues random opaque bearer tokens. Oracle stores token hashes and checks session expiry and account status. Sessions last eight hours. Flutter holds the token in memory, so refreshing the page requires signing in again.
- Flask enforces booking ownership, organizer ownership, event-specific co-organizer permissions, and admin access on API requests.

## Business rules

- **Publishing.** Create a draft, add active ticket tiers, submit for approval, and have an admin publish it. Venue capacity limits ticket allocations. The backend blocks overlaps with published or ongoing events at the same venue. Booking closes 24 hours before the event starts.
- **Discovery and workspace.** Discover lists published events that have not ended. Events awaiting a new schedule stay out of Discover until republished. Cancelled events cannot be edited or checked in. **Delete from workspace** hides an event in its owner's organizer list and preserves the event and its bookings.
- **Checkout.** Reservations hold tickets for up to 15 minutes, capped by booking close. Checkout requires acceptance of the current cancellation policy. UPI and debit/credit card are supported by the simulated flow. Netbanking appears as a disabled option. Card and UPI details entered in the form stay local.
- **Refunds.** Standard attendee cancellations refund 100% at seven days or more, 75% from three days to under seven days, 50% from 24 hours to under three days, and 0% under 24 hours. Percentages apply to the paid share of each ticket. Organizer cancellation and eligible attendee cancellations when the organizer rescheduled the event after payment follow the automatic full-refund path.
- **Waitlists and check-in.** Attendees can join the waitlist when all currently on-sale tickets are unavailable and the event is at least 24 hours away. Check-in accepts a ticket QR code from two hours before the event starts through its end. The organizer's check-in list shows only successful check-ins.

## Test and troubleshoot

```powershell
Set-Location C:\Eventify\backend
python -m unittest discover -s tests -q

Set-Location C:\Eventify\flutter
flutter analyze
flutter test
```

The backend suite uses an isolated SQLite adapter. Flutter tests cover widget behavior and offline receipt PDF generation. See [backend checks](backend/README.md#checks-and-preview-data) for the read-only Oracle check and optional live integration script.

| Symptom | What to check |
| --- | --- |
| `/api/health` does not respond | Confirm Flask is running on the same port you entered. |
| `/api/health` works and `/api/ready` fails | Check Oracle is running and use `python check_connection.py` to verify credentials and schema. |
| Browser root returns 404 | Check that `flutter/build/web/index.html` exists. Rebuild with `API_BASE_URL=/api` if necessary. |
| Postman says **Send a JSON object** | Use **Body → raw → JSON** and send a JSON object such as `{}` where the endpoint permits an empty body. |
| Postman says **Method not allowed** | Check whether the route expects GET or POST in the [API reference](backend/README.md#api-reference). |
| **Reservation expired** | Create a new reservation and complete checkout while it is active. |

[Backend guide](backend/README.md) · [Flutter guide](flutter/README.md) · [Implementation history](PROGRESS.md)
