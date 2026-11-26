import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:http/http.dart' as http;
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:pdf/widgets.dart' as pw;
import 'package:printing/printing.dart';
import 'package:qr_flutter/qr_flutter.dart';
import 'package:share_plus/share_plus.dart';

void main() => runApp(const EventifyApp());


Future<Uint8List> buildReceiptPdf(Map<String, dynamic> receipt) async {
  final font = pw.Font.ttf(await rootBundle.load('assets/fonts/NotoSans-Regular.ttf'));
  final pdf = pw.Document();
  pdf.addPage(pw.MultiPage(theme: pw.ThemeData.withFont(base: font), build: (_) => [
    pw.Header(text: 'Eventify receipt'),
    for (final item in List<Map<String, dynamic>>.from(receipt['cards'] ?? [])) ...[
      pw.Text(item['title']?.toString() ?? ''), pw.Text(item['subtitle']?.toString() ?? ''),
      for (final row in item['rows'] ?? []) pw.Text('${row[0]}: ${row[1]}'), pw.SizedBox(height: 12),
    ],
  ]));
  return pdf.save();
}

class ApiError implements Exception {
  final String message;
  final int status;
  ApiError(this.message, this.status);
  @override
  String toString() => message;
}

class Api {
  static const base = String.fromEnvironment('API_BASE_URL', defaultValue: 'http://10.0.2.2:5000/api');
  final http.Client client;
  String? token;
  List<String> roles = [];
  Api({http.Client? client}) : client = client ?? http.Client();
  Future<http.Response> request(String method, String path, {Map<String, dynamic>? data, Map<String, String>? query}) async {
    final uri = Uri.parse('$base$path').replace(queryParameters: query);
    final headers = <String, String>{'Content-Type': 'application/json', if (token != null) 'Authorization': 'Bearer $token'};
    final response = await (method == 'GET' ? client.get(uri, headers: headers) : client.post(uri, headers: headers, body: jsonEncode(data ?? {}))).timeout(const Duration(seconds: 25));
    if (response.statusCode >= 400) {
      String message = 'Request failed. Try again.';
      try { message = (jsonDecode(response.body) as Map)['error']?.toString() ?? message; } catch (_) {}
      throw ApiError(message, response.statusCode);
    }
    return response;
  }
  Future<Map<String, dynamic>> get(String path, [Map<String, String>? query]) async => Map<String, dynamic>.from(jsonDecode((await request('GET', path, query: query)).body) as Map);
  Future<Map<String, dynamic>> post(String path, Map<String, dynamic> data) async => Map<String, dynamic>.from(jsonDecode((await request('POST', path, data: data)).body) as Map);
  void clear() { token = null; roles = []; }
}

class EventifyApp extends StatelessWidget {
  final Api? api;
  const EventifyApp({super.key, this.api});
  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Eventify', debugShowCheckedModeBanner: false,
    theme: ThemeData(useMaterial3: true), locale: const Locale('en', 'GB'),
    supportedLocales: const [Locale('en', 'GB')],
    localizationsDelegates: GlobalMaterialLocalizations.delegates,
    home: EventifyHome(api: api ?? Api()),
  );
}

class Place {
  final String name;
  final dynamic id;
  final Map<String, String> args;
  const Place(this.name, [this.id, this.args = const {}]);
}

class EventifyHome extends StatefulWidget {
  final Api api;
  const EventifyHome({super.key, required this.api});
  @override
  State<EventifyHome> createState() => _EventifyHomeState();
}

class _EventifyHomeState extends State<EventifyHome> {
  Place place = const Place('discover');
  final List<Place> history = [];
  final TextEditingController search = TextEditingController();
  String city = 'All India';
  Map<String, dynamic>? document;
  String? error;
  bool loading = false;
  bool busy = false;
  int generation = 0;
  int formGeneration = 0;
  Timer? poll;
  Api get api => widget.api;
  @override
  void initState() { super.initState(); load(); }
  @override
  void dispose() { poll?.cancel(); search.dispose(); api.client.close(); super.dispose(); }
  void message(Object value) {
    if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(value.toString())));
  }
  Future<void> load({bool quiet = false}) async {
    poll?.cancel();
    final current = ++generation;
    if (!quiet) setState(() { formGeneration++; loading = true; error = null; });
    try {
      final data = await api.get('/screens/${place.name}', {
        ...place.args, if (place.id != null) 'id': place.id.toString(),
        if (place.name == 'discover') 'query': search.text,
        if (place.name == 'discover') 'city': city,
      });
      if (!mounted || current != generation) return;
      setState(() { document = data; loading = false; error = null; api.roles = List<String>.from(data['roles'] ?? []); });
      if (data['poll'] == true) poll = Timer.periodic(const Duration(seconds: 5), (_) { if (!busy && mounted) { load(quiet: true); } });
    } catch (e) {
      if (!mounted || current != generation) return;
      setState(() { loading = false; error = e.toString(); });
      if (e is ApiError && e.status == 401 && api.token != null) { api.clear(); resetPrivateState(); }
    }
  }
  void resetPrivateState() { poll?.cancel(); generation++; history.clear(); search.clear(); city = 'All India'; document = null; }
  Future<bool> authenticate() async {
    final result = await Navigator.of(context).push<bool>(MaterialPageRoute(builder: (_) => AccountPage(api: api)));
    if (!mounted || result != true) return false;
    resetPrivateState();
    return true;
  }
  Future<void> go(Place next) async {
    const public = ['discover', 'event'];
    if (!public.contains(next.name) && api.token == null && !await authenticate()) return;
    if (!mounted) return;
    history.add(place); place = next; document = null; await load();
  }
  Future<void> logout() async {
    try { await api.post('/auth/logout', {}); } catch (_) {}
    api.clear(); resetPrivateState(); place = const Place('discover'); await load();
  }
  Future<void> run(Map<String, dynamic> action, [Map<String, dynamic>? values]) async {
    if (action['screen'] != null) {
      return go(Place(action['screen'].toString(), action['id'], Map<String, dynamic>.from(action['args'] ?? {}).map((key, value) => MapEntry(key, value.toString()))));
    }
    if (api.token == null && !await authenticate()) return;
    if (!mounted || busy) return;
    if (action['export'] == 'calendar') {
      try {
        final response = await api.request('GET', '/calendar/${action['id']}');
        if (!mounted) return;
        final box = context.findRenderObject() as RenderBox?;
        await SharePlus.instance.share(ShareParams(files: [XFile.fromData(response.bodyBytes, mimeType: 'text/calendar', name: 'eventify.ics')], fileNameOverrides: ['eventify.ics'], sharePositionOrigin: box == null ? null : box.localToGlobal(Offset.zero) & box.size));
      } catch (e) { message(e); }
      return;
    }
    final command = action['command'].toString();
    if (['cancel-unpaid', 'cancel-tickets', 'event-status', 'remove-discount', 'revoke-invite', 'user-status'].contains(command)) {
      final prompt = switch ((command, action['data']?['decision'])) {
        ('event-status', 'Postpone') => 'Publish the new schedule and notify affected attendees?',
        ('event-status', 'Cancel') => 'Cancel this event?',
        ('cancel-tickets', _) => 'Cancel the selected tickets under the published refund policy?',
        _ => 'Continue with this action?',
      };
      final yes = await showDialog<bool>(context: context, builder: (context) => AlertDialog(title: const Text('Confirm action'), content: Text(prompt), actions: [TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Go back')), FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Confirm'))]));
      if (yes != true) return;
    }
    if (!mounted) return;
    setState(() => busy = true);
    try {
      final data = <String, dynamic>{...Map<String, dynamic>.from(action['data'] ?? {}), ...?values};
      if (['test-payment', 'confirm-booking'].contains(command)) data.putIfAbsent('request_key', () => '${DateTime.now().microsecondsSinceEpoch}-${Random.secure().nextInt(4294967296)}');
      final response = await api.post('/actions/$command', {'id': action['id'], 'data': data});
      if (!mounted) return;
      final result = Map<String, dynamic>.from(response['result'] ?? {});
      if (result['signed_out'] == true) { api.clear(); resetPrivateState(); place = const Place('discover'); }
      else if (['reserve', 'claim-waitlist'].contains(command)) { history.add(place); place = Place('booking', result['booking_id']); }
      else if (command == 'cancel-unpaid') { history.clear(); place = const Place('bookings'); }
      else if (command == 'save-event') { place = Place('manage', result['event_id']); }
      message('Saved.');
      await load(quiet: place.name == 'booking');
    } catch (e) {
      message(e);
      if (e is ApiError && e.status == 401) { api.clear(); resetPrivateState(); place = const Place('discover'); await load(); }
    } finally { if (mounted) setState(() => busy = false); }
  }
  Future<void> printReceipt() async {
    if (document == null) return;
    try {
      final fresh = await api.get('/screens/receipt', {'id': place.id.toString()});
      final bytes = await buildReceiptPdf(fresh);
      await Printing.layoutPdf(onLayout: (_) async => bytes);
    } catch (e) { message(e); }
  }
  Widget actionButton(dynamic raw) {
    final action = Map<String, dynamic>.from(raw);
    return Padding(padding: const EdgeInsets.only(right: 8, bottom: 8), child: OutlinedButton(onPressed: busy ? null : () => run(action), child: Text(action['label'].toString())));
  }
  Widget policyTable(Map<dynamic, dynamic> table) {
    final headers = table['headers'] as List;
    final rows = table['rows'] as List;
    final note = table['note']?.toString() ?? '';
    final theme = Theme.of(context);
    Widget cell(dynamic value, {bool header = false}) => Padding(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 9),
      child: Semantics(
        header: header,
        child: Text(value.toString(), style: header ? theme.textTheme.labelLarge : null),
      ),
    );

    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Table(
          defaultVerticalAlignment: TableCellVerticalAlignment.middle,
          border: TableBorder(horizontalInside: BorderSide(color: theme.dividerColor)),
          columnWidths: {
            0: FlexColumnWidth(headers.length == 3 ? 1.2 : 1.3),
            if (headers.length == 2) 1: const FlexColumnWidth(1.7),
          },
          children: [
            TableRow(
              decoration: BoxDecoration(color: theme.colorScheme.surfaceContainerHighest),
              children: [for (final heading in headers) cell(heading, header: true)],
            ),
            for (final row in rows)
              TableRow(children: [for (final value in row as List) cell(value)]),
          ],
        ),
        if (note.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: Text(note, style: theme.textTheme.bodySmall),
          ),
      ]),
    );
  }

  Widget recordCard(dynamic raw) {
    final item = Map<String, dynamic>.from(raw);
    return Card(child: Padding(padding: const EdgeInsets.all(16), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      if (item['image'] != null) Padding(padding: const EdgeInsets.only(bottom: 16), child: ClipRRect(borderRadius: BorderRadius.circular(12), child: Image.network(Uri.base.resolve(Api.base).resolve(item['image'].toString()).toString(), height: 210, width: double.infinity, fit: BoxFit.cover, semanticLabel: item['title']?.toString(), errorBuilder: (context, error, stackTrace) => const SizedBox(height: 120, child: Center(child: Icon(Icons.event, size: 48)))))),
      Text(item['title']?.toString() ?? '', style: Theme.of(context).textTheme.titleMedium),
      if ((item['subtitle'] ?? '').toString().isNotEmpty) Padding(padding: const EdgeInsets.symmetric(vertical: 8), child: Text(item['subtitle'].toString())),
      for (final row in item['rows'] ?? []) Padding(padding: const EdgeInsets.symmetric(vertical: 4), child: Text('${row[0]}: ${row[1]}')),
      if (item['policy_table'] case final Map table) policyTable(table),
      if (item['qr'] != null) Center(child: Semantics(label: 'Ticket QR code', child: QrImageView(data: item['qr'].toString(), size: 220))),
      Wrap(children: [for (final action in item['actions'] ?? []) actionButton(action)]),
    ])));
  }

  Widget eventGrid(Iterable<dynamic> events) {
    return LayoutBuilder(
      builder: (context, constraints) {
        const gap = 12.0;
        const minimumCardWidth = 280.0;
        final columns = ((constraints.maxWidth + gap) / (minimumCardWidth + gap))
            .floor()
            .clamp(1, 4);
        final cardWidth = (constraints.maxWidth - gap * (columns - 1)) / columns;
        return Wrap(
          spacing: gap,
          runSpacing: gap,
          children: [
            for (final event in events)
              SizedBox(width: cardWidth, child: recordCard(event)),
          ],
        );
      },
    );
  }

  Iterable<Widget> dashboardCards(List<dynamic> cards) sync* {
    if (place.name == 'discover' && cards.isNotEmpty) {
      yield eventGrid(cards);
    } else if (place.name == 'organizer') {
      final events = <dynamic>[];
      for (final card in cards) {
        final actions = card['actions'] as List? ?? const [];
        if (actions.any((action) => action['screen'] == 'manage')) {
          events.add(card);
        } else {
          yield recordCard(card);
        }
      }
      if (events.isNotEmpty) yield eventGrid(events);
    } else {
      yield* cards.map(recordCard);
    }
  }

  @override
  Widget build(BuildContext context) {
    final cards = document?['cards'] as List? ?? const [];
    final entries = <(String, String, IconData)>[
      ('Discover', 'discover', Icons.explore), ('Saved events', 'saved', Icons.favorite_border),
      ('Bookings', 'bookings', Icons.confirmation_number_outlined), ('Waitlists', 'waitlists', Icons.list),
      ('Notifications', 'notifications', Icons.notifications_none), ('Profile', 'profile', Icons.person_outline),
      if (api.roles.contains('Organizer')) ('Organizer workspace', 'organizer', Icons.event),
      if (api.roles.contains('Admin')) ('Admin control center', 'admin', Icons.admin_panel_settings_outlined),
    ];
    return Scaffold(
      appBar: AppBar(title: Text(document?['title']?.toString() ?? 'Eventify'), actions: [IconButton(onPressed: loading ? null : load, tooltip: 'Refresh', icon: const Icon(Icons.refresh)), if (history.isNotEmpty) IconButton(onPressed: () { place = history.removeLast(); load(); }, tooltip: 'Back', icon: const Icon(Icons.arrow_back))]),
      drawer: Drawer(child: SafeArea(child: ListView(children: [
        const ListTile(title: Text('Eventify')),
        for (final entry in entries) ListTile(leading: Icon(entry.$3), title: Text(entry.$1), selected: place.name == entry.$2, onTap: () { Navigator.pop(context); go(Place(entry.$2)); }),
        const Divider(),
        ListTile(leading: const Icon(Icons.login), title: Text(api.token == null ? 'Login / Create an Account' : 'Log out'), onTap: () async { Navigator.pop(context); if (api.token != null) { await logout(); } else if (await authenticate()) { place = const Place('discover'); await load(); } }),
      ]))),
      body: SafeArea(child: loading ? const Center(child: CircularProgressIndicator()) : error != null ? Center(child: Padding(padding: const EdgeInsets.all(24), child: Column(mainAxisSize: MainAxisSize.min, children: [Text(error!), const SizedBox(height: 16), FilledButton(onPressed: load, child: const Text('Retry')), if (api.token == null) TextButton(onPressed: () async { if (await authenticate()) { await load(); } }, child: const Text('Sign in'))]))) : RefreshIndicator(onRefresh: load, child: ListView(padding: const EdgeInsets.all(16), children: [
        if (document?['search'] == true) ...[
          TextField(controller: search, decoration: const InputDecoration(labelText: 'Search events', suffixIcon: Icon(Icons.search)), onSubmitted: (_) => load()),
          DropdownButtonFormField<String>(initialValue: city, decoration: const InputDecoration(labelText: 'City'), items: [for (final value in document?['cities'] ?? ['All India']) DropdownMenuItem(value: value.toString(), child: Text(value.toString()))], onChanged: (value) { city = value ?? 'All India'; load(); }),
        ],
        if (busy) const LinearProgressIndicator(),
        Wrap(children: [for (final action in document?['actions'] ?? []) actionButton(action)]),
        ...dashboardCards(cards),
        for (final raw in document?['forms'] ?? []) SchemaForm(key: ValueKey('$formGeneration-${place.name}-${place.id}-${raw['command']}-${raw['id']}-${raw['title']}'), schema: Map<String, dynamic>.from(raw), api: api, schedule: document?['schedule'] == true, enabled: !busy, onSubmit: (values) => run(Map<String, dynamic>.from(raw), values)),
        if (document?['print'] == true)
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: FilledButton.icon(
              onPressed: printReceipt,
              icon: const Icon(Icons.print),
              label: const Text('Print receipt'),
            ),
          ),
        if (cards.isEmpty && (document?['forms'] as List? ?? []).isEmpty) const Padding(padding: EdgeInsets.all(24), child: Text('No records to show.')),
      ]))),
    );
  }
}

class SchemaForm extends StatefulWidget {
  final Map<String, dynamic> schema;
  final Api api;
  final bool schedule;
  final bool enabled;
  final Future<void> Function(Map<String, dynamic>) onSubmit;
  const SchemaForm({super.key, required this.schema, required this.api, required this.onSubmit, this.schedule = false, this.enabled = true});
  @override
  State<SchemaForm> createState() => _SchemaFormState();
}

class _SchemaFormState extends State<SchemaForm> {
  final formKey = GlobalKey<FormState>();
  final Map<String, dynamic> values = {};
  final Map<String, TextEditingController> controllers = {};
  String? feedback;
  List<Map<String, dynamic>> get fields => List<Map<String, dynamic>>.from(widget.schema['fields']);

  bool isVisible(Map<String, dynamic> field) {
    final conditions = field['visible_when'] as Map<String, dynamic>?;
    return conditions == null || conditions.entries.every((entry) => values[entry.key] == entry.value);
  }
  @override
  void initState() {
    super.initState();
    for (final field in fields) {
      final key = field['key'].toString(); final type = field['type'];
      values[key] = field['value'] ?? (type == 'bool' ? false : type == 'multi' ? <String>[] : null);
      if (type == 'choice' && values[key] != null) values[key] = values[key].toString();
      controllers[key] = TextEditingController(text: displayValue(field));
    }
  }
  @override
  void dispose() { for (final c in controllers.values) { c.dispose(); } super.dispose(); }
  String pad(int n) => n.toString().padLeft(2, '0');
  String displayValue(Map<String, dynamic> field) {
    final value = values[field['key']]; if (value == null) return '';
    if (['datetime', 'readonly', 'birthdate'].contains(field['type'])) {
      final parsed = DateTime.tryParse(value.toString());
      if (parsed == null) return value.toString();
      final dt = field['type'] == 'birthdate' ? parsed : parsed.toUtc().add(const Duration(hours: 5, minutes: 30));
      return '${pad(dt.day)}/${pad(dt.month)}/${dt.year}${field['type'] == 'birthdate' ? '' : ' ${pad(dt.hour)}:${pad(dt.minute)}'}';
    }
    return value.toString();
  }
  Future<void> chooseDate(Map<String, dynamic> field) async {
    final key = field['key'].toString(); final birth = field['type'] == 'birthdate';
    final ist = DateTime.now().toUtc().add(const Duration(hours: 5, minutes: 30));
    final today = DateTime(ist.year, ist.month, ist.day);
    final cutoffYear = today.year - 18;
    final lastDay = DateTime(cutoffYear, today.month + 1, 0).day;
    final cutoff = DateTime(cutoffYear, today.month, min(today.day, lastDay));
    final old = DateTime.tryParse(values[key]?.toString() ?? '');
    final oldLocal = old == null ? null : birth ? old : old.toUtc().add(const Duration(hours: 5, minutes: 30));
    final earliest = birth ? DateTime(1900) : oldLocal != null && oldLocal.isBefore(today) ? DateTime(oldLocal.year, oldLocal.month, oldLocal.day) : today;
    final latest = birth ? cutoff : DateTime(today.year + 30);
    var initial = oldLocal == null ? (birth ? cutoff : today) : DateTime(oldLocal.year, oldLocal.month, oldLocal.day);
    if (initial.isBefore(earliest)) initial = earliest;
    if (initial.isAfter(latest)) initial = latest;
    final picked = await showDatePicker(context: context, initialDate: initial, firstDate: earliest, lastDate: latest, locale: const Locale('en', 'GB'));
    if (!mounted || picked == null) return;
    if (birth) {
      values[key] = '${picked.year}-${pad(picked.month)}-${pad(picked.day)}';
    } else {
      final time = await showTimePicker(context: context, initialTime: TimeOfDay(hour: oldLocal?.hour ?? ist.hour, minute: oldLocal?.minute ?? ist.minute), builder: (context, child) => MediaQuery(data: MediaQuery.of(context).copyWith(alwaysUse24HourFormat: true), child: child!));
      if (!mounted || time == null) return;
      values[key] = DateTime.utc(picked.year, picked.month, picked.day, time.hour, time.minute).subtract(const Duration(hours: 5, minutes: 30)).toIso8601String();
    }
    setState(() => controllers[key]!.text = displayValue(field));
    await updateSchedule(key);
  }
  Future<void> updateSchedule(String key) async {
    if (!widget.schedule || !['category_id', 'start_datetime', 'end_datetime'].contains(key) || ['category_id', 'start_datetime', 'end_datetime'].any((k) => values[k] == null)) return;
    try {
      final response = await widget.api.post('/schedule', {'category_id': values['category_id'], 'start_datetime': values['start_datetime'], 'end_datetime': values['end_datetime']});
      if (!mounted) return;
      setState(() {
        feedback = null;
        for (final name in ['booking_start_datetime', 'booking_end_datetime']) {
          values[name] = response[name]; controllers[name]!.text = displayValue(fields.firstWhere((f) => f['key'] == name));
        }
      });
    } catch (e) { if (mounted) setState(() => feedback = e.toString()); }
  }
  Widget control(Map<String, dynamic> field) {
    final key = field['key'].toString(); final label = field['label'].toString(); final type = field['type'];
    final options = List<Map<String, dynamic>>.from(field['options'] ?? []);
    if (type == 'bool') return CheckboxListTile(contentPadding: EdgeInsets.zero, title: Text(label), value: values[key] == true, onChanged: widget.enabled ? (v) => setState(() => values[key] = v ?? false) : null);
    if (type == 'multi') return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(label), for (final option in options) CheckboxListTile(title: Text(option['label'].toString()), value: (values[key] as List).contains(option['value'].toString()), onChanged: widget.enabled ? (selected) { setState(() { final list = List<String>.from(values[key]); selected == true ? list.add(option['value'].toString()) : list.remove(option['value'].toString()); values[key] = list; }); } : null)]);
    if (type == 'choice') return DropdownButtonFormField<String>(isExpanded: true, initialValue: options.any((o) => o['value'].toString() == values[key]) ? values[key] as String? : null, decoration: InputDecoration(labelText: label), items: [if (field['required'] != true) const DropdownMenuItem(value: '', child: Text('None')), for (final o in options) DropdownMenuItem(value: o['value'].toString(), child: Text(o['label'].toString(), overflow: TextOverflow.ellipsis))], onChanged: widget.enabled ? (v) { setState(() => values[key] = v); updateSchedule(key); } : null, validator: (v) => field['required'] == true && (v == null || v.isEmpty) ? 'Select an option.' : null);
    final dateType = ['birthdate', 'datetime', 'readonly'].contains(type);
    return TextFormField(controller: controllers[key], enabled: widget.enabled, readOnly: dateType,
      obscureText: type == 'password', maxLines: type == 'multiline' ? 4 : 1,
      keyboardType: type == 'number' ? const TextInputType.numberWithOptions(decimal: true) : type == 'email' ? TextInputType.emailAddress : TextInputType.text,
      decoration: InputDecoration(
        labelText: label,
        suffixIcon: type == 'scan'
            ? IconButton(
                tooltip: 'Scan ticket',
                icon: const Icon(Icons.qr_code_scanner),
                onPressed: !widget.enabled ? null : () async {
                  final token = await Navigator.push<String>(context, MaterialPageRoute(builder: (_) => const ScanPage()));
                  if (mounted && token != null) {
                    setState(() { values[key] = token; controllers[key]!.text = token; });
                  }
                },
              )
            : dateType && type != 'readonly'
                ? IconButton(
                    tooltip: type == 'birthdate' ? 'Choose date of birth' : 'Choose date and time',
                    onPressed: widget.enabled ? () => chooseDate(field) : null,
                    icon: const Icon(Icons.calendar_month),
                  )
                : null,
      ),
      onTap: dateType && type != 'readonly' ? () => chooseDate(field) : null,
      onChanged: (value) => values[key] = value,
      validator: (v) {
        final value = v?.trim() ?? '';
        if (field['required'] == true && value.isEmpty) {
          return field['required_message']?.toString() ?? 'This field is required.';
        }
        final maxBytes = field['max_bytes'] as int?;
        if (maxBytes != null && utf8.encode(value).length > maxBytes) {
          return '$label is too long. Enter a shorter value.';
        }
        if (type == 'number' && value.isNotEmpty && num.tryParse(value) == null) {
          return 'Enter a number.';
        }
        return null;
      },
    );
  }
  @override
  Widget build(BuildContext context) => Card(child: Padding(padding: const EdgeInsets.all(16), child: Form(key: formKey, child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
    Text(widget.schema['title'].toString(), style: Theme.of(context).textTheme.titleMedium),
    for (final field in fields.where(isVisible))
      Padding(
        key: ValueKey(field['key']),
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: control(field),
      ),
    if (feedback != null) Text(feedback!),
    const SizedBox(height: 8),
    Align(
      alignment: AlignmentDirectional.centerStart,
      child: FilledButton(
        onPressed: !widget.enabled ? null : () async {
          if (formKey.currentState!.validate()) {
            await widget.onSubmit({
              for (final field in fields.where(isVisible))
                field['key'].toString(): values[field['key']],
            });
          }
        },
        child: Text((widget.schema['submit_label'] ?? 'Submit').toString()),
      ),
    ),
  ]))));
}

class AccountPage extends StatefulWidget {
  final Api api;
  const AccountPage({super.key, required this.api});
  @override
  State<AccountPage> createState() => _AccountPageState();
}

class _AccountPageState extends State<AccountPage> {
  String mode = 'Login';
  bool busy = false;
  String? error;
  @override
  Widget build(BuildContext context) {
    final fields = <Map<String, dynamic>>[
      if (mode == 'Create account') ...[
        {'key': 'full_name', 'label': 'Full name', 'type': 'text', 'required': true},
        {'key': 'role', 'label': 'Account role', 'type': 'choice', 'value': 'Attendee', 'required': true, 'options': [{'value': 'Attendee', 'label': 'Attendee'}, {'value': 'Organizer', 'label': 'Organizer'}]},
        {
          'key': 'organization_name',
          'label': 'Organization name',
          'type': 'text',
          'required': true,
          'required_message': 'Enter your organization name.',
          'max_bytes': 200,
          'visible_when': {'role': 'Organizer'},
        },
      ],
      {'key': 'email', 'label': 'Email', 'type': 'email', 'required': true},
      {'key': 'password', 'label': 'Password', 'type': 'password', 'required': true},
    ];
    return Scaffold(appBar: AppBar(title: const Text('Login / Create an Account')), body: SafeArea(child: ListView(padding: const EdgeInsets.all(16), children: [
      DropdownButtonFormField<String>(initialValue: mode, items: [for (final value in ['Login', 'Create account', 'Admin login']) DropdownMenuItem(value: value, child: Text(value))], onChanged: busy ? null : (value) => setState(() { mode = value!; error = null; })),
      if (error != null) Padding(padding: const EdgeInsets.all(16), child: Text(error!)),
      SchemaForm(key: ValueKey(mode), api: widget.api, enabled: !busy, schema: {
        'title': mode,
        'submit_label': mode == 'Create account' ? 'Create account' : 'Sign in',
        'fields': fields,
      }, onSubmit: (values) async {
        setState(() { busy = true; error = null; });
        try {
          final result = await widget.api.post(mode == 'Create account' ? '/auth/register' : '/auth/login', {...values, 'admin': mode == 'Admin login'});
          if (!mounted) return;
          widget.api.token = result['token'].toString(); widget.api.roles = List<String>.from(result['user']['roles']);
          if (context.mounted) Navigator.pop(context, true);
        } catch (e) { if (mounted) setState(() => error = e.toString()); }
        finally { if (mounted) setState(() => busy = false); }
      }),
      if (mode != 'Create account')
        Align(
          alignment: AlignmentDirectional.centerStart,
          child: TextButton(
            onPressed: busy ? null : () => Navigator.push<void>(
              context, MaterialPageRoute(builder: (_) => PasswordResetPage(api: widget.api)),
            ),
            child: const Text('Forgot password?'),
          ),
        ),
    ])));
  }
}

class PasswordResetPage extends StatefulWidget {
  const PasswordResetPage({super.key, required this.api});
  final Api api;

  @override
  State<PasswordResetPage> createState() => _PasswordResetPageState();
}

class _PasswordResetPageState extends State<PasswordResetPage> {
  bool codeRequested = false;
  bool busy = false;
  String? message;

  Future<void> submit(Map<String, dynamic> values) async {
    setState(() { busy = true; message = null; });
    try {
      if (codeRequested) {
        await widget.api.post('/auth/reset-password', values);
        if (!mounted) return;
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Password updated. Sign in with your new password.')),
        );
        Navigator.pop(context);
      } else {
        final response = await widget.api.post('/auth/forgot-password', values);
        if (!mounted) return;
        setState(() {
          codeRequested = true;
          message = response['message'].toString();
        });
      }
    } catch (error) {
      if (mounted) setState(() => message = error.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Reset password')),
    body: SafeArea(
      child: ListView(padding: const EdgeInsets.all(16), children: [
        if (message != null)
          Padding(padding: const EdgeInsets.all(8), child: Text(message!)),
        SchemaForm(
          key: ValueKey(codeRequested),
          api: widget.api,
          enabled: !busy,
          schema: {
            'title': codeRequested ? 'Enter your code and new password' : 'Request a reset code',
            'submit_label': codeRequested ? 'Reset password' : 'Send reset code',
            'fields': <Map<String, dynamic>>[
              if (!codeRequested)
                {'key': 'email', 'label': 'Account email', 'type': 'email', 'required': true},
              if (codeRequested) ...[
                {'key': 'code', 'label': 'Code from your email', 'type': 'text', 'required': true},
                {'key': 'password', 'label': 'New password', 'type': 'password', 'required': true},
                {'key': 'confirm_password', 'label': 'Confirm password', 'type': 'password', 'required': true},
              ],
            ],
          },
          onSubmit: submit,
        ),
        if (codeRequested)
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: TextButton(
              onPressed: busy ? null : () => setState(() { codeRequested = false; message = null; }),
              child: const Text('Use a different email or request another code'),
            ),
          ),
      ]),
    ),
  );
}

class ScanPage extends StatefulWidget {
  const ScanPage({super.key});
  @override
  State<ScanPage> createState() => _ScanPageState();
}
class _ScanPageState extends State<ScanPage> {
  bool captured = false;
  @override
  Widget build(BuildContext context) => Scaffold(appBar: AppBar(title: const Text('Scan ticket')), body: MobileScanner(onDetect: (capture) {
    if (captured) return;
    for (final barcode in capture.barcodes) {
      if (barcode.rawValue != null) { captured = true; Navigator.pop(context, barcode.rawValue); break; }
    }
  }));
}
