from pathlib import Path
import re

SQL_FOLDER = Path(__file__).resolve().parents[1] / 'database'
SQL_FILES = ('001_core.sql', '002_extensions.sql', '003_password_resets.sql')

def schema_source():
    return '\n'.join((SQL_FOLDER / name).read_text(encoding='utf-8-sig') for name in SQL_FILES)

def inspect_schema(connection):
    source = schema_source()
    expected_tables = set(re.findall(r'CREATE TABLE\s+(\w+)', source, re.I))
    expected_constraints = set(re.findall(r'CONSTRAINT\s+(\w+)', source, re.I))
    expected_sequences = set(re.findall(r'CREATE SEQUENCE\s+(\w+)', source, re.I))
    issues = []
    with connection.cursor() as cursor:
        cursor.execute('SELECT table_name FROM user_tables')
        tables = {row[0] for row in cursor}
        for name in sorted(expected_tables - tables):
            issues.append('Missing table: ' + name)
        cursor.execute('SELECT constraint_name, status, validated FROM user_constraints')
        constraints = {row[0].upper(): (row[1], row[2]) for row in cursor}
        for name in sorted(expected_constraints):
            state = constraints.get(name.upper())
            if state != ('ENABLED', 'VALIDATED'):
                issues.append('Missing, disabled or unvalidated constraint: ' + name)
        cursor.execute('SELECT sequence_name FROM user_sequences')
        sequences = {row[0] for row in cursor}
        for name in sorted(expected_sequences - sequences):
            issues.append('Missing sequence: ' + name)
        for statement in source.split(';'):
            match = re.search(r'CREATE TABLE\s+(\w+)\s*\((.*)\)\s*$', statement, re.I | re.S)
            if not match or match[1] not in tables:
                continue
            columns = re.findall(r'(?:^|,)\s*(\w+)\s+(?:NUMBER|VARCHAR2|CHAR|CLOB|TIMESTAMP|DATE)\b', match[2], re.I)
            cursor.execute('SELECT column_name FROM user_tab_columns WHERE table_name=:name', name=match[1])
            existing = {row[0].upper() for row in cursor}
            for column in columns:
                if column.upper() not in existing:
                    issues.append('Missing column: ' + match[1] + '.' + column)
        if 'APP_LOCK' in tables:
            cursor.execute('SELECT COUNT(*) FROM APP_LOCK WHERE lock_id=1')
            if cursor.fetchone()[0] != 1:
                issues.append('Missing application lock row')
    return issues
