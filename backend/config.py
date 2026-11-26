import os
from pathlib import Path

KEYS = ('ORACLE_USER', 'ORACLE_PASSWORD', 'ORACLE_DSN',
        'SMTP_HOST', 'SMTP_PORT', 'SMTP_USER', 'SMTP_PASSWORD', 'SMTP_FROM')

def load_settings(path=None):
    path = Path(path) if path else Path(__file__).with_name('.env')
    values = {'ORACLE_DSN': 'localhost:1521/FREEPDB1'}
    if path.exists():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            key, separator, value = line.partition('=')
            key = key.strip()
            if separator and key in KEYS:
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                values[key] = value
    for key in KEYS:
        if key in os.environ:
            values[key] = os.environ[key]
    return values
