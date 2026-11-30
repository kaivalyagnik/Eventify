# Eventify Flutter client

The Flutter client renders Eventify's Discover, account, booking, organizer, and admin screens. The documented delivery is Flutter Web on Windows, served by Flask. See the [project README](../README.md#run-locally-with-powershell) for the full startup sequence.

## Build the browser app

From PowerShell in `C:\Eventify\flutter`:

```powershell
flutter pub get
flutter build web --dart-define=API_BASE_URL=/api --no-web-resources-cdn
```

The build output is `build/web`. With `API_BASE_URL=/api`, the browser sends API requests to the same host and port as the page. Start Flask from `C:\Eventify\backend` and open [http://127.0.0.1:5020/](http://127.0.0.1:5020/). Rebuild after Dart or web entry-point changes and refresh the browser.

If this workspace already has the local SDK and populated package cache, use the following PowerShell setup in place of the normal dependency and build commands.

```powershell
$env:PATH = "C:\Eventify\.tools\flutter\bin;$env:PATH"
$env:PUB_CACHE = 'C:\Eventify\.pub-cache'
$env:APPDATA = 'C:\Eventify\.tool-appdata'
flutter --suppress-analytics pub get --offline
flutter --suppress-analytics build web --dart-define=API_BASE_URL=/api --no-web-resources-cdn --no-pub
```

`API_BASE_URL` is a compile-time setting. Its source fallback is the Android emulator address `http://10.0.2.2:5000/api`. Android and iOS project scaffolding is present in `android/` and `ios/`. Native targets need an API address reachable from the device and their own build and permission setup.

## Source map

| Path or component | Responsibility |
| --- | --- |
| [lib/main.dart](lib/main.dart) | App entry point and main Flutter source. |
| `Api` | Sends HTTP requests, serializes JSON, adds the bearer header, and turns response errors into `ApiError`. The token stays in memory. |
| `EventifyApp` and `EventifyHome` | Configure Material UI and maintain screen navigation, filters, role-dependent menus, and periodic booking refresh. |
| `SchemaForm` | Converts field metadata into controls, validates input, and submits visible fields that are not marked `local_only`. |
| `AccountPage` and `ScanPage` | Handle login and registration forms and return scanned QR values to the check-in form. |
| `buildReceiptPdf()` | Builds the receipt locally using the bundled Noto Sans font in [assets/fonts/](assets/fonts/). |
| [web/index.html](web/index.html) | Browser entry point that loads Flutter's generated bootstrap script. |
| [pubspec.yaml](pubspec.yaml) and [pubspec.lock](pubspec.lock) | Declare dependencies and assets and record resolved package versions. |
| [analysis_options.yaml](analysis_options.yaml) and [test/](test/) | Dart analyzer settings and Flutter widget and PDF tests. |

### How Flutter and Flask share a screen

Flutter fetches `/api/screens/<name>` and renders the returned `cards`, `actions`, and `forms`. A dropdown is built from the field's options. A date field opens a picker, and a scan field opens the camera. A submitted action goes to `/api/actions/<name>`. Flutter then refreshes the screen or opens the record returned by the backend. For example, `reserve` returns a booking ID that Flutter uses to open checkout. Flask enforces access and the business rules for those operations.

## Packages

| Package | Use |
| --- | --- |
| `flutter` and `flutter_localizations` | Material widgets and localized controls. |
| `http` | Requests to the Flask API. |
| `qr_flutter` and `mobile_scanner` | Draw ticket QR codes and scan them at check-in. |
| `pdf` and `printing` | Generate the receipt and open the platform print interface. |
| `share_plus` | Shares the calendar file returned by Flask. |
| `flutter_test` and `flutter_lints` | Widget testing and static-analysis rules. |

## Checks

```powershell
flutter analyze
flutter test
```

The tests cover account screens, navigation, checkout refresh and form behavior, responsive layout, and receipt PDF generation. Camera, printing, and file sharing depend on browser or device support.
