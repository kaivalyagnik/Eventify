import 'dart:convert';
import 'package:eventify_mobile/main.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  testWidgets('Check-in requires a QR scan and exposes no editable ticket field', (tester) async {
    var submissions = 0;
    await tester.pumpWidget(MaterialApp(home: Scaffold(
      body: SchemaForm(
        api: Api(client: MockClient((_) async => http.Response('{}', 200))),
        schema: {
          'title': 'Check in a ticket',
          'submit_label': 'Check in',
          'fields': [
            {'key': 'token', 'label': 'Scan ticket QR code', 'type': 'scan', 'required': true},
            {'key': 'location', 'label': 'Entry point', 'type': 'text', 'required': false},
          ],
        },
        onSubmit: (_) async { submissions++; },
      ),
    )));

    expect(find.widgetWithText(OutlinedButton, 'Scan ticket QR code'), findsOneWidget);
    expect(find.byType(TextFormField), findsOneWidget);
    expect(find.widgetWithText(TextFormField, 'Entry point'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilledButton, 'Check in'));
    await tester.pump();
    expect(find.text('Scan a ticket QR code.'), findsOneWidget);
    expect(submissions, 0);
  });

  testWidgets('Admin navigation shows the control center and hides attendee sections', (tester) async {
    final api = Api(client: MockClient((_) async => http.Response(jsonEncode({
      'title': 'Discover events',
      'roles': ['Admin'],
    }), 200)))..token = 'admin-session';
    await tester.pumpWidget(EventifyApp(api: api));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Open navigation menu'));
    await tester.pumpAndSettle();

    expect(find.text('Discover'), findsOneWidget);
    expect(find.text('Admin control center'), findsOneWidget);
    expect(find.text('Saved events'), findsNothing);
    expect(find.text('Bookings'), findsNothing);
    expect(find.text('Waitlists'), findsNothing);
  });

  testWidgets('Policy table wraps its cells on a narrow screen', (tester) async {
    final client = MockClient((_) async => http.Response(jsonEncode({
      'title': 'Organizer workspace',
      'cards': [{
        'title': 'Hosting policy',
        'policy_table': {
          'headers': ['Event category', 'Minimum lead time', 'Recommended lead time'],
          'rows': [['Music and sports', '1 month', '2 months']],
          'note': 'Bookings close 24 hours before the event.',
        },
      }],
    }), 200));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.binding.setSurfaceSize(const Size(320, 640));
    await tester.pumpWidget(EventifyApp(api: Api(client: client)));
    await tester.pumpAndSettle();

    expect(find.byType(Table), findsOneWidget);
    final category = tester.getTopLeft(find.text('Music and sports'));
    final minimum = tester.getTopLeft(find.text('1 month'));
    final recommended = tester.getTopLeft(find.text('2 months'));
    expect(category.dx, lessThan(minimum.dx));
    expect(minimum.dx, lessThan(recommended.dx));
    expect(find.text('Bookings close 24 hours before the event.'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Form actions stay compact while fields fill their card', (tester) async {
    final client = MockClient((_) async => http.Response('{}', 200));
    await tester.pumpWidget(MaterialApp(home: Scaffold(
      body: SchemaForm(
        api: Api(client: client),
        schema: {
          'title': 'Personal information',
          'submit_label': 'Save changes',
          'fields': [{'key': 'full_name', 'label': 'Full name', 'type': 'text'}],
        },
        onSubmit: (_) async {},
      ),
    )));

    expect(find.text('Personal information'), findsOneWidget);
    final button = find.widgetWithText(FilledButton, 'Save changes');
    final field = find.byType(TextFormField);
    expect(tester.getSize(button).width, lessThan(tester.getSize(field).width));
    expect(tester.getTopLeft(button).dx, tester.getTopLeft(field).dx);
  });

  testWidgets('Guest can discover events without credentials', (tester) async {
    final client = MockClient((request) async {
      expect(request.url.path, '/api/screens/discover');
      expect(request.headers.containsKey('Authorization'), isFalse);
      return http.Response(jsonEncode({
        'title': 'Discover events',
        'cards': [{'title': 'Design Futures Workshop'}],
        'roles': <String>[],
      }), 200);
    });
    await tester.pumpWidget(EventifyApp(api: Api(client: client)));
    await tester.pumpAndSettle();
    expect(find.text('Discover events'), findsOneWidget);
    expect(find.text('Design Futures Workshop'), findsOneWidget);
    expect(find.text('Retry'), findsNothing);
  });

  testWidgets('Failed discovery request can be retried', (tester) async {
    var attempts = 0;
    final client = MockClient((request) async {
      attempts++;
      if (attempts == 1) {
        return http.Response(jsonEncode({'error': 'Temporarily unavailable'}), 503);
      }
      return http.Response(jsonEncode({'title': 'Discover events', 'cards': []}), 200);
    });
    await tester.pumpWidget(EventifyApp(api: Api(client: client)));
    await tester.pumpAndSettle();
    expect(find.text('Temporarily unavailable'), findsOneWidget);
    await tester.tap(find.text('Retry'));
    await tester.pumpAndSettle();
    expect(attempts, 2);
    expect(find.text('No records to show.'), findsOneWidget);
    expect(find.text('Temporarily unavailable'), findsNothing);
  });

  testWidgets('Dashboard places event cards side by side when space allows', (tester) async {
    final client = MockClient((request) async => http.Response(jsonEncode({
      'title': 'Discover events',
      'cards': [
        {'title': 'Design workshop'},
        {'title': 'Music festival'},
        {'title': 'Tech conference'},
      ],
    }), 200));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.binding.setSurfaceSize(const Size(1000, 700));
    await tester.pumpWidget(EventifyApp(api: Api(client: client)));
    await tester.pumpAndSettle();

    final first = find.text('Design workshop');
    final second = find.text('Music festival');
    final third = find.text('Tech conference');
    expect(tester.getTopLeft(second).dy, tester.getTopLeft(first).dy);
    expect(tester.getTopLeft(third).dx, greaterThan(tester.getTopLeft(second).dx));

    await tester.binding.setSurfaceSize(const Size(390, 700));
    await tester.pumpAndSettle();
    expect(tester.getTopLeft(second).dx, tester.getTopLeft(first).dx);
    expect(tester.getTopLeft(second).dy, greaterThan(tester.getTopLeft(first).dy));
    expect(tester.takeException(), isNull);
  });
}
