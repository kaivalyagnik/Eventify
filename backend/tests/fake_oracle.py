import re
import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from store import Store

sqlite3.register_adapter(Decimal,str)
sqlite3.register_adapter(datetime,lambda d:d.isoformat(' '))
sqlite3.register_converter('TIMESTAMP',lambda raw:datetime.fromisoformat(raw.decode()))
sqlite3.register_converter('DATE',lambda raw:datetime.fromisoformat(raw.decode()))

class Cursor:
    def __init__(self,connection): self.connection=connection; self.raw=connection.raw.cursor(); self.special=None
    def __enter__(self): return self
    def __exit__(self,*args): self.raw.close()
    def execute(self,sql,params=None):
        params=params or {}
        if 'EVENTIFY_IDS.NEXTVAL' in sql:
            self.connection.sequence+=1
            self.special=[(self.connection.sequence,)];return
        sql=re.sub(r' FOR UPDATE WAIT \d+','',sql)
        sql=re.sub(r'FETCH FIRST (\d+) ROW ONLY',r'LIMIT \1',sql)
        self.raw.execute(sql,params)
    @property
    def description(self): return [('ID',)] if self.special is not None else self.raw.description
    def __iter__(self):
        if self.special is not None: return iter(self.special)
        names=[c[0].lower() for c in self.raw.description]
        amounts={'price','ticket_price','discount_value','minimum_booking_amount','maximum_discount_amount','subtotal_amount','discount_amount','platform_fee','tax_amount','amount','refund_amount','paid_share','revenue'}
        return iter([tuple(Decimal(str(v)) if v is not None and k in amounts else v for k,v in zip(names,row)) for row in self.raw.fetchall()])

class TestConnection:
    def __init__(self):
        self.raw=sqlite3.connect(':memory:',detect_types=sqlite3.PARSE_DECLTYPES)
        self.raw.execute('PRAGMA foreign_keys=ON')
        self.sequence=1000000
        folder=Path(__file__).resolve().parents[2]/'database'
        for file in ('001_core.sql','002_extensions.sql','003_password_resets.sql'):
            source=(folder/file).read_text(encoding='utf-8-sig')
            source=re.sub(r'CREATE SEQUENCE[^;]+;','',source)
            source=re.sub(r'(\w+) IS JSON',r'(\1 IS NULL OR json_valid(\1))',source)
            source=source.replace('VARCHAR2','VARCHAR')
            source=re.sub(r'NUMBER\([^)]*\)','NUMERIC',source)
            self.raw.executescript(source.replace('COMMIT;',''))
        self.raw.commit()
    def cursor(self): return Cursor(self)
    def commit(self): self.raw.commit()
    def rollback(self): self.raw.rollback()
    def close(self): pass
