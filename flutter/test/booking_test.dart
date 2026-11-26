import 'dart:convert';
import 'dart:async';
import 'package:eventify_mobile/main.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  testWidgets('Polling resumes after a failed request spans a refresh tick', (tester) async {
    final pending = Completer<http.Response>();
    var reads = 0;
    final api = Api(client: MockClient((request) async {
      if (request.method == 'POST') return pending.future;
      reads++;
      return http.Response(jsonEncode({'title': 'Pending booking', 'poll': true,
        'actions': [{'label': 'Confirm booking', 'command': 'confirm-booking', 'id': 1}]
      }), 200);
    }))..token = 'attendee';
    await tester.pumpWidget(EventifyApp(api: api));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Confirm booking'));
    await tester.pump(const Duration(seconds: 6));
    expect(reads, 1);
    pending.complete(http.Response('{"error":"Please retry"}', 400));
    await tester.pumpAndSettle();
    await tester.pump(const Duration(seconds: 6));
    await tester.pumpAndSettle();
    expect(reads, greaterThan(1));
    await tester.pumpWidget(const SizedBox());
  });
  testWidgets('Polling preserves attendees and confirmation submits edited details', (tester) async {
    Map<String, dynamic>? submitted;
    var reads = 0;
    var confirmed = false;
    final api = Api(client: MockClient((request) async {
      if (request.method == 'POST') {
        submitted = Map<String, dynamic>.from(jsonDecode(request.body)['data']);
        confirmed = true;
        return http.Response('{"result":{}}', 200);
      }
      if (request.url.path.endsWith('/discover')) {
        return http.Response(jsonEncode({'title': 'Discover', 'actions': [
          {'label': 'Open reservation', 'screen': 'booking', 'id': 1}
        ]}), 200);
      }
      reads++;
      return http.Response(jsonEncode({
        'title': 'Booking', 'poll': !confirmed,
        'cards': [{'title': confirmed ? 'Confirmed' : 'Pending'}],
        'forms': confirmed ? [] : [{
          'title': 'Attendee details', 'submit_label': 'Confirm booking',
          'command': 'confirm-booking', 'id': 1, 'fields': [
            {'key': 'holder_name_10', 'label': 'Attendee name', 'type': 'text', 'value': 'Original', 'required': true},
            {'key': 'holder_email_10', 'label': 'Attendee email', 'type': 'email', 'value': 'original@example.com', 'required': true}
          ]
        }]
      }), 200);
    }))..token = 'attendee';
    await tester.pumpWidget(EventifyApp(api: api));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Open reservation'));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextFormField, 'Attendee name'), 'Updated attendee');
    await tester.enterText(find.widgetWithText(TextFormField, 'Attendee email'), 'updated@example.com');
    await tester.pump(const Duration(seconds: 6));
    await tester.pumpAndSettle();
    expect(reads, greaterThan(1));
    expect(find.text('Updated attendee'), findsOneWidget);
    await tester.ensureVisible(find.text('Confirm booking'));
    await tester.tap(find.text('Confirm booking'));
    await tester.pumpAndSettle();
    expect(submitted?['holder_name_10'], 'Updated attendee');
    expect(submitted?['holder_email_10'], 'updated@example.com');
    expect(submitted?['request_key'], matches(RegExp(r'^\d+-\d+$')));
    expect(find.text('Confirmed'), findsOneWidget);
    expect(find.text('Confirm booking'), findsNothing);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });
}
