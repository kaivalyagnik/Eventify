# Eventify backend

The Flask backend serves Flutter Web, exposes the Eventify API, and uses Oracle for application state. For installation and browser startup, see the [project README](../README.md#run-locally-with-powershell).

## Configuration and commands

Run backend commands from `C:\Eventify\backend`. Install Python dependencies from [requirements.txt](requirements.txt).

| Setting | Purpose |
| --- | --- |
| `ORACLE_USER` | Dedicated database account that owns the Eventify schema. App accounts are managed separately. |
| `ORACLE_PASSWORD` | Password for the database account. Keep it in the local environment or gitignored `.env`. |
| `ORACLE_DSN` | Oracle connection string. The local default is `localhost:1521/FREEPDB1`. |

Environment variables override `.env`. Copy [.env.example](.env.example) when configuring a new checkout. Use a dedicated schema user with permission to connect, create its application objects during setup, and use its assigned tablespace.

| Command | Use |
| --- | --- |
| `python check_connection.py` | Read-only connection and schema check. |
| `python -m flask --app app:create_app init-db` | Initializes an empty dedicated schema with [core tables](../database/001_core.sql), [extensions](../database/002_extensions.sql), and initial categories. The command refuses a schema that already contains objects. |
| `python -m flask --app app:create_app create-admin` | Prompts for the new administrator's email, name, and password. |
| `python -m flask --app app:create_app run --host 127.0.0.1 --port 5020` | Starts the local development server for the API and built Flutter Web app. |
| `python -m flask --app app:create_app tick` | Runs one cycle of reservation, waitlist, payment, refund, and event-status processing. |
| `python worker.py` | Runs processing continuously at approximately ten-second intervals. |

## API reference

Set the Postman environment variable `base_url` to `http://127.0.0.1:5020`. Append the paths below to `{{base_url}}`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Checks Flask without connecting to Oracle. |
| GET | `/api/ready` | Checks database access and basic schema objects. |
| POST | `/api/auth/register` | Registers an attendee or organizer and returns a session. |
| POST | `/api/auth/login` | Signs in and returns the bearer token and account roles. |
| POST | `/api/auth/logout` | Revokes the session for the supplied bearer token. |
| GET | `/api/screens/<name>` | Returns screen JSON. Some screens accept a record `id` or filters in the query string. |
| POST | `/api/schedule` | Previews booking dates for `category_id`, `start_datetime`, and `end_datetime`. Dates include a timezone offset or `Z`. |
| POST | `/api/actions/<name>` | Dispatches a workflow command with an optional record `id` and a `data` object. |
| GET | `/api/calendar/<booking_id>` | Exports an `.ics` file for an eligible confirmed booking. |

Flask also serves the built app at `/` and bundled cover images at `/media/events/<filename>`. In [app.py](app.py), search for `@app.get` and `@app.post` to find the routes. Screen definitions are in [screens.py](screens.py). Commands and permission checks are in [service.py](service.py), with direct handling in `app.py` for confirmation, test payments, password changes, and event status updates.

### Postman walkthrough

1. Send `POST /api/auth/login` with a raw JSON object containing `email` and `password`. Add `"admin": true` for an admin account. Save the response's `token` as a private Postman variable. Under **Authorization**, select **Bearer Token** for protected calls.
2. Send `GET /api/screens/discover`, then open `GET /api/screens/event?id={{event_id}}` for a bookable event. Obtain a ticket type ID from the event screen.
3. Send `POST /api/actions/reserve` with the JSON below. Use numeric values for the ID variables.

```json
{
  "id": null,
  "data": {
    "event_id": {{event_id}},
    "items": [{"ticket_type_id": {{ticket_type_id}}, "quantity": 1}]
  }
}
```

4. Save `result.booking_id` as `booking_id`. While the reservation is active, send `POST /api/actions/accept-policy` with `{"id": {{booking_id}}, "data": {"agree": true}}`.
5. Send `POST /api/actions/confirm-booking` with `{"id": {{booking_id}}, "data": {"request_key": "{{request_key}}", "payment_method": "upi"}}`. Use a fresh request key for a new confirmation and reuse it when repeating the same request. The local flow accepts `upi` or `card`. View the result with `GET /api/screens/booking?id={{booking_id}}`.
6. To cancel an eligible paid ticket, send `POST /api/actions/cancel-tickets` with the booking ID as `id` and `ticket_ids` and `reason` in `data`. View the booking again to see the result. With an admin token, `GET /api/screens/admin-refunds` shows the reviewable refunds and their forms.

The screen response describes available actions at the current workflow stage. For example, an event editor form contains the command, record ID, and field keys for `save-event`. Successful action responses use `{"ok": true, "result": {...}}`. Errors use `{"error": "..."}`. A protected request with a missing or invalid session normally returns `401`. A signed-in request denied by a permission check can return `403`.

## Request processing

`app.py` acquires a connection from the Oracle pool and locks the `APP_LOCK` row for application transactions. This serializes competing workflows such as ticket reservations. It resolves session identity using the hash of the supplied bearer token. Then the screen or service layer reads and writes records through [store.py](store.py). The transaction commits on success and rolls back when an exception occurs. Shared validation and financial arithmetic use [rules.py](rules.py). Screen and action routes also run housekeeping, so screen requests can advance records that are already due for processing.

## Checks and preview data

```powershell
python -m unittest discover -s tests -q
python check_connection.py
```

The unit tests use an in-memory SQLite adapter that translates the Oracle SQL patterns needed by the suite. `check_connection.py` checks the configured Oracle connection, expected schema objects, and application lock row.

- `python seed_preview.py` writes a local preview dataset and creates `PREVIEW_ACCESS.local.md` when creating preview accounts. A completed seed is tracked by an audit marker. Repeating it leaves existing preview dates, credentials, and inventory in place.
- `python verify_preview.py` checks the data available for populated screens.
- `python verify_integration.py` exercises workflows against the configured Oracle database and rolls back temporary changes. It needs an open published event with an active paid ticket tier to copy. The check briefly holds the application lock, and consumed sequence values can leave gaps.
