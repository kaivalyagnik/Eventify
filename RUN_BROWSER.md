# Eventify browser delivery

Flutter Web + Flask + Oracle on Windows. Android/iOS configuration is excluded. No payment gateway is connected; payment/refund records do not transfer money.

## Start

Keep Oracle running. Database settings are in `backend/.env`; keep credentials private. Do not initialize the already-populated schema again.

In a terminal opened in `C:\Eventify\backend`:

```powershell
python -m flask --app app:create_app run --host 127.0.0.1 --port 5005 --reload
```

Open http://127.0.0.1:5005/ and keep the terminal open. The development server reloads Python changes; its interactive debugger is disabled. If the port is occupied, check the existing server's revision or stop its terminal with Ctrl+C before starting another. Browser refresh does not restart an old backend.

http://127.0.0.1:5005/api/health should report revision `password-reset-v1`. If **Send reset code** returns HTTP 405, check this revision and open Eventify on port 5005. The `password_reset_email` field shows whether a reset sender is configured. See [password reset email setup](backend/README.md#enable-password-reset-email) to enable delivery. `/api/ready` should report `ready`. Earlier ports 5000-5004 may serve older code.

If an older Flask process is still serving port 5005, stop it in its original terminal. You can also start the updated server on a different port:

```powershell
python -m flask --app app:create_app run --host 127.0.0.1 --port 5015
```

Open http://127.0.0.1:5015/ so the browser and API use the same server.

In a second terminal in `C:\Eventify\backend`:

```powershell
python worker.py
```

The worker checks pending work every ten seconds and normally prints nothing on success. Leave it running for background processing. Restart it after Python changes; it does not reload automatically. For one cycle, use `python -m flask --app app:create_app tick`.

## Accounts and data

Preview credentials are in `backend/PREVIEW_ACCESS.local.md`. The existing administrator password is unchanged. Refreshing the browser clears its in-memory login session. Guests can browse without signing in.

Preview dates and inventory change normally. Rerunning `seed_preview.py` does not reset the dataset. Events can disappear from Discover because of their status, date, selected city or search.

## Rebuild after Flutter changes

From `C:\Eventify\flutter`:

```powershell
$env:PATH = "C:\Eventify\.tools\flutter\bin;$env:PATH"
$env:PUB_CACHE = 'C:\Eventify\.pub-cache'
$env:APPDATA = 'C:\Eventify\.tool-appdata'
flutter --suppress-analytics pub get --offline
flutter --suppress-analytics analyze --no-pub
flutter --suppress-analytics test --no-pub
flutter --suppress-analytics build web --dart-define=API_BASE_URL=/api --no-web-resources-cdn --no-pub
```

Refresh with Ctrl+F5 afterward. Flask serves `flutter/build/web`; no separate Flutter server is required. The verified local cache supports offline resolution. A fresh computer needs normal `flutter pub get` with internet access first.

The receipt font is bundled with its license, so PDF generation no longer downloads it. Printing/calendar sharing still depend on browser capabilities. Opening a print dialog does not establish that a physical page was printed.

## Optional regression checks (not required for relocation)

From `C:\Eventify\backend`:

```powershell
python -m unittest discover -s tests -q
python check_connection.py
python verify_integration.py
```

Unit tests use an isolated SQLite adapter. The connection check is read-only. The integration check exercises Flask routes against Oracle with temporary users, an event, checkout, exports, cancellation/refund and logout. It requires an open published event with an active paid tier to copy. All integration changes are rolled back, including on failure; Oracle sequence gaps remain. It briefly holds the application lock, so run it when you are not actively booking through the UI.

## Browser acceptance checklist

1. Browse/filter as a guest. Save, waitlist and checkout must require login.
2. Accept policies, edit attendee details, wait ten seconds and confirm. Details must survive automatic refresh; repeat confirmation must not duplicate tickets.
3. Open confirmed tickets, Receipt, Print receipt and Add to calendar. These must be unavailable before confirmation.
4. Apply/remove eligible discounts and check totals. Deactivated offers must not be newly applied.
5. Cancel a paid ticket and review its frozen eligible refund. Admins cannot manually review their own refunds.
6. Check organizer submission, admin moderation, suspension, team permissions and audit reasons.
7. Check in a ticket during its allowed window. A repeat check-in must fail. Only checked-in attendees can review after the event ends.

## Verification limits

Phase 10 checked 98 backend tests, 8 Flutter tests, static analysis, a web release build, Flask-to-Oracle integration and browser discovery/details/login gating at desktop and narrow width. All 77 hosted packages matched pub.dev archive hashes and cached file contents; see `dependency-verification.json`. The online dependency command crashed on this host; verified offline resolution succeeded.

The web build still emits a Cupertino icon-font warning. Checked Material screens rendered correctly. Physical printing, camera hardware, every browser's sharing behavior, stress testing and public production deployment are not certified. Android, Java and iOS configurations were not changed.



