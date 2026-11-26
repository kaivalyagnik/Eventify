import 'dart:convert';
import 'package:eventify_mobile/main.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('Receipt PDF uses its bundled font without a network download', () async {
    final bytes = await buildReceiptPdf({'cards': [
      {'title': 'EV-RECEIPT', 'subtitle': 'Workshop', 'rows': [
        ['Total', 'INR 1,499.00'], ['Attendee', 'Maya Rao']
      ]}
    ]});
    expect(ascii.decode(bytes.take(5).toList()), '%PDF-');
    expect(bytes.length, greaterThan(1000));
  });
}
