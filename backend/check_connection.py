import oracledb
from config import load_settings
from schema_check import inspect_schema

def main():
    values = load_settings()
    if not all(values.get(key) for key in ('ORACLE_USER', 'ORACLE_PASSWORD', 'ORACLE_DSN')) or values.get('ORACLE_PASSWORD') == 'replace_locally':
        print('NOT CONFIGURED: enter database credentials in backend/.env locally.')
        return 2
    try:
        with oracledb.connect(user=values['ORACLE_USER'], password=values['ORACLE_PASSWORD'], dsn=values['ORACLE_DSN'], tcp_connect_timeout=5) as connection:
            connection.call_timeout = 15000
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1 FROM dual')
                assert cursor.fetchone()[0] == 1
            print('PASS: authenticated Oracle connection and read-only query.')
            print('Database version:', connection.version)
            issues = inspect_schema(connection)
            for issue in issues:
                print('FAIL:', issue)
            if issues:
                return 1
            print('PASS: expected tables, column names, named constraints, sequence and lock row present.')
            return 0
    except oracledb.Error as error:
        print('FAIL: Oracle connection/query error', getattr(error.args[0], 'full_code', type(error).__name__))
        return 1

if __name__ == '__main__':
    raise SystemExit(main())
