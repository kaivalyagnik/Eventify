# Current browser delivery

Use [RUN_BROWSER.md](../RUN_BROWSER.md) for current port 5005 startup, rebuild, testing and troubleshooting instructions. Earlier phase notes below are historical. Android/iOS configuration is excluded.

# Eventify mobile

Flutter Android/iOS client for the Flask and Oracle Eventify application. The interface uses standard Material widgets. The current implementation is being reviewed in bounded phases; see ../PROGRESS.md for verified results and remaining work.

## Layout

- lib/main.dart: application, API client, account screens and schema-driven forms.
- test/widget_test.dart: guest discovery and failed-request recovery checks.
- ../backend: Flask APIs and isolated tests.
- ../database: normalized Oracle schema and extensions.

## Local checks

With Flutter on PATH, run from this folder:

```powershell
flutter pub get
flutter analyze
flutter test --no-pub
```

Run backend tests from ../backend:

```powershell
python -m unittest discover -s tests -v
```

The Phase 1 environment used Flutter 3.44.8 and Dart 3.12.2 with a workspace-local PUB_CACHE at ../.pub-cache. Set PUB_CACHE to that absolute path if reusing the resolved local packages. Offline dependency resolution is available with `flutter pub get --offline` when the cache is complete. Keep pubspec.lock with the application source.

## API connection

API_BASE_URL is a Dart build-time setting. The default is http://10.0.2.2:5000/api for the Android emulator. Physical devices and iOS require an address reachable from that device. Oracle credentials belong only in backend configuration, never in the Flutter app.

```powershell
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:5000/api
```

Native network and camera configuration, device builds and live integration are pending. This command is a launch recipe, not a claim that device integration has been verified. Backend setup instructions will be completed in Phase 2. No real payment gateway is included.

## Browser on Windows

The browser build has been added and verified on 11 November 2026. No Android, Java or iOS setup changes are needed for this mode.

Build from the flutter folder:

```powershell
flutter build web --dart-define=API_BASE_URL=/api --no-web-resources-cdn
```

Then run from the backend folder:

```powershell
python -m flask --app app:create_app run --host 127.0.0.1 --port 5001
```

Open http://127.0.0.1:5001/ in your browser. Flask serves both the compiled Flutter interface and /api endpoints, so no cross-origin configuration is necessary. Keep the server terminal running. Rebuild after Dart source changes; restart Flask after Python changes. The browser output is in flutter/build/web. Use ../RUN_BROWSER.md for the relocated C:\Eventify toolchain and current port 5005 instructions.

