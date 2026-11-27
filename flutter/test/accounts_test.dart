import 'dart:async';
import 'dart:convert';
import 'package:eventify_mobile/main.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  testWidgets('Signup shows and validates organization name only for organizers', (tester) async {
    final requests = <Map<String, dynamic>>[];
    final api = Api(client: MockClient((request) async {
      expect(request.url.path, '/api/auth/register');
      requests.add(jsonDecode(request.body) as Map<String, dynamic>);
      return http.Response('{"token":"registered","user":{"roles":["Organizer"]}}', 201);
    }));
    await tester.binding.setSurfaceSize(const Size(800, 800));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(MaterialApp(home: AccountPage(api: api)));
    await tester.tap(find.byType(DropdownButtonFormField<String>).first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Create account').last);
    await tester.pumpAndSettle();

    final organization = find.widgetWithText(TextFormField, 'Organization name');
    expect(organization, findsNothing);
    await tester.tap(find.byType(DropdownButtonFormField<String>).last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Organizer').last);
    await tester.pumpAndSettle();
    expect(organization, findsOneWidget);

    await tester.enterText(find.widgetWithText(TextFormField, 'Full name'), 'Example Organizer');
    await tester.enterText(find.widgetWithText(TextFormField, 'Email'), 'person@example.com');
    await tester.enterText(find.widgetWithText(TextFormField, 'Password'), 'Password123');
    final submit = find.widgetWithText(FilledButton, 'Create account');
    await tester.tap(submit);
    await tester.pumpAndSettle();
    expect(find.text('Enter your organization name.'), findsOneWidget);
    await tester.enterText(organization, List.filled(101, 'é').join());
    await tester.tap(submit);
    await tester.pumpAndSettle();
    expect(find.text('Organization name is too long. Enter a shorter value.'), findsOneWidget);
    expect(requests, isEmpty);

    await tester.enterText(organization, 'Example Events');
    await tester.tap(submit);
    await tester.pumpAndSettle();
    expect(requests.single['organization_name'], 'Example Events');
  });

  testWidgets('Guest saving opens login without writing data', (tester) async {
    var writes = 0;
    final api = Api(client: MockClient((request) async {
      if (request.method == 'POST') writes++;
      return http.Response(jsonEncode({
        'title': 'Discover events',
        'actions': [{'label': 'Save event', 'command': 'wishlist', 'id': 1}],
      }), 200);
    }));
    await tester.pumpWidget(EventifyApp(api: api));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Save event'));
    await tester.pumpAndSettle();
    expect(find.text('Login / Create an Account'), findsOneWidget);
    expect(find.text('Forgot password?'), findsNothing);
    expect(writes, 0);
    await tester.tap(find.byTooltip('Back'));
    await tester.pumpAndSettle();
    expect(api.token, isNull);
    expect(writes, 0);
  });

  testWidgets('Leaving a pending login cannot sign in later', (tester) async {
    final login = Completer<http.Response>();
    final api = Api(client: MockClient((request) async {
      if (request.url.path.endsWith('/auth/login')) return login.future;
      return http.Response(jsonEncode({
        'title': 'Discover events',
        'actions': [{'label': 'Save event', 'command': 'wishlist', 'id': 1}],
      }), 200);
    }));
    await tester.pumpWidget(EventifyApp(api: api));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Save event'));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextFormField, 'Email'), 'person@example.com');
    await tester.enterText(find.widgetWithText(TextFormField, 'Password'), 'Password123');
    await tester.tap(find.widgetWithText(FilledButton, 'Sign in'));
    await tester.pump();
    await tester.tap(find.byTooltip('Back'));
    await tester.pumpAndSettle();
    login.complete(http.Response(jsonEncode({'token': 'late-token', 'user': {'roles': ['Attendee']}}), 200));
    await tester.pumpAndSettle();
    expect(api.token, isNull);
    expect(find.text('Discover events'), findsOneWidget);
  });
  testWidgets('Login clears guest search and saves under the new account', (tester) async {
    String? lastQuery;
    String? savedAuthorization;
    final api = Api(client: MockClient((request) async {
      if (request.url.path.endsWith('/auth/login')) {
        return http.Response(jsonEncode({'token': 'account-a', 'user': {'roles': ['Attendee']}}), 200);
      }
      if (request.url.path.endsWith('/actions/wishlist')) {
        savedAuthorization = request.headers['Authorization'];
        return http.Response(jsonEncode({'result': {}}), 200);
      }
      lastQuery = request.url.queryParameters['query'];
      return http.Response(jsonEncode({
        'title': 'Discover events', 'search': true, 'cities': ['All India'],
        'actions': [{'label': 'Save event', 'command': 'wishlist', 'id': 1}],
      }), 200);
    }));
    await tester.pumpWidget(EventifyApp(api: api));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextField, 'Search events'), 'guest query');
    await tester.tap(find.text('Save event'));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextFormField, 'Email'), 'person@example.com');
    await tester.enterText(find.widgetWithText(TextFormField, 'Password'), 'Password123');
    await tester.tap(find.widgetWithText(FilledButton, 'Sign in'));
    await tester.pumpAndSettle();
    expect(lastQuery, '');
    expect(savedAuthorization, 'Bearer account-a');
    expect(find.text('guest query'), findsNothing);
  });

}
