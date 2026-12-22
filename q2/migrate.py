"""Translate the Quicken reader projection into normalized, fixed-point Q2 rows."""

from datetime import datetime, timezone
import json

from . import fixed, quicken
from .quicken import BackupError


LEDGER = ('accounts', 'payees', 'actions', 'tags', 'downloads', 'transactions', 'entries')
MONEY = set('''amount commission fees taxes withholding state_withholding cost_basis
               placeholder_target_balance placeholder_cost_basis initial_cost_basis
               latest_cost_basis before_cost_basis after_cost_basis after_position_cost_basis'''.split())
UNITS = set('''units placeholder_target_units placeholder_units_on_target_date
               placeholder_cost_basis_units initial_units latest_units before_units
               after_units after_position_units shares_per_contract'''.split())
DOMAINS = {**dict.fromkeys(MONEY, 0), **dict.fromkeys(UNITS, 1)}


def scales_for(source):
    scales = [8, 8]
    for entity in LEDGER:
        fields = [c[1] for c in source.execute(f'PRAGMA table_info({entity})') if c[1] in DOMAINS]
        if fields:
            for row in source.execute(f"SELECT id,{','.join(fields)} FROM {entity}"):
                for name in fields:
                    if row[name] is not None:
                        try:
                            _, scale = fixed.coefficient(quicken.decimal_value(row[name]))
                        except ValueError as exc:
                            raise BackupError(f"{entity}.{name} at source ID {row['id']}: {exc}") from exc
                        index = DOMAINS[name]
                        scales[index] = max(scales[index], scale)
    return tuple(scales)


def account_kind(raw):
    code = raw or ''
    if code.startswith(('DEFERREDCOMP', 'RETIREMENT')):
        return 'retirement'
    if code.startswith('BROKERAGE'):
        return 'brokerage'
    if code in ('CHECKING', 'SAVINGS', 'ASSET', 'LIABILITY', 'LOAN',
                'CREDITCARD', 'MORTGAGE', 'CASH', 'MUTUALFUND'):
        return code.lower()
    return 'other'


def category_check(db):
    leftover = db.execute("""
        WITH RECURSIVE tree(id) AS (
            SELECT id FROM categories WHERE parent_id IS NULL
            UNION ALL SELECT c.id FROM categories c JOIN tree ON c.parent_id=tree.id
        )
        SELECT id FROM categories EXCEPT SELECT id FROM tree LIMIT 1
    """).fetchone()
    if leftover:
        raise BackupError('Category cycle or missing parent')


class Migration:
    def __init__(self, source, db, scales):
        self.source, self.db, self.scales = source, db, scales
        self.ids = {}
        self.batch = 1

    def allocate(self, entity):
        """Assign Q2 keys in source order. No assumption about GUID uniqueness."""
        columns = {c[1] for c in self.source.execute(f'PRAGMA table_info({entity})')}
        select = ['id'] + sorted(columns & {'guid', 'quicken_id'})
        if entity == 'tags':
            select.append('entity')
        ids = self.ids[entity] = {}

        def mappings():
            query = f"SELECT {','.join(select)} FROM {entity} ORDER BY id"
            for assigned, row in enumerate(self.source.execute(query), 1):
                record = dict(row)
                target = 'categories' if record.get('entity') == 'CategoryTag' else entity
                ids[row['id']] = assigned
                yield (self.batch, entity, row['id'], record.get('guid'),
                       record.get('quicken_id'), target, assigned)
        self.db.executemany('INSERT INTO source_records VALUES(?,?,?,?,?,?,?)', mappings())

    def insert(self, target, rows):
        """Remap foreign keys and encode fields according to the destination schema."""
        names = [c[1] for c in self.db.execute(f'PRAGMA table_info({target})')]
        relations = {r[3]: r[2] for r in self.db.execute(f'PRAGMA foreign_key_list({target})')}
        relations.pop("currency", None)
        if 'id' in names:
            relations['id'] = target
        numeric = {key: self.scales[DOMAINS[key]] for key in names if key in DOMAINS}

        def converted():
            for row in rows:
                values = dict(row)
                try:
                    for key, reference in relations.items():
                        if values[key] is not None:
                            values[key] = self.ids[reference][values[key]]
                    for key, scale in numeric.items():
                        if values[key] is not None:
                            values[key] = fixed.encode(quicken.decimal_value(values[key]), scale)
                except (ValueError, KeyError) as exc:
                    raise BackupError(f"{target}.{key} at source ID {row['id']}: {exc}") from exc
                yield tuple(values[name] for name in names)
        return self.db.executemany(f"INSERT INTO {target} VALUES({','.join('?' for _ in names)})",
                                   converted()).rowcount

    def ledger(self):
        self.db.executemany('INSERT INTO currencies VALUES(?)',
                            self.source.execute('SELECT DISTINCT currency FROM accounts'))
        self.insert('accounts', (dict(row, kind=account_kind(row['type']), hidden=0)
                                 for row in self.source.execute('SELECT * FROM accounts')))
        for name in ('payees', 'actions', 'downloads', 'entries', 'entry_tags'):
            self.insert(name, self.source.execute(f'SELECT * FROM {name}'))
        self.insert('categories', self.source.execute("SELECT * FROM tags WHERE entity='CategoryTag'"))
        self.insert('tags', self.source.execute("SELECT * FROM tags WHERE entity IS NOT 'CategoryTag'"))
        category_check(self.db)
        self.insert('transactions', self.source.execute("""
            SELECT *, CASE entity WHEN 'CashFlowTransaction' THEN 'cash'
                        WHEN 'InvestmentTransaction' THEN 'investment' ELSE 'other' END kind
            FROM transactions
        """))
        self.insert('download_matches', self.source.execute("""
            SELECT id AS transaction_id, download_id FROM transactions WHERE download_id IS NOT NULL
        """))
        if self.source.execute("""
            SELECT 1 FROM transfers a
            LEFT JOIN transfers b ON b.entry_id=a.other_entry_id
            LEFT JOIN entries e ON e.id=a.other_entry_id
            LEFT JOIN transactions t ON t.id=e.transaction_id
            WHERE a.status='paired' AND (
                b.status IS NOT 'paired' OR b.other_entry_id IS NOT a.entry_id
                OR a.entry_id=a.other_entry_id OR a.other_account_id IS NOT t.account_id)
            LIMIT 1
        """).fetchone():
            raise BackupError('Nonreciprocal transfer in source')
        self.insert('transfers', self.source.execute("""
            SELECT * FROM transfers WHERE status='paired' AND entry_id<other_entry_id
        """))
        self.insert('transfer_references', self.source.execute("""
            SELECT * FROM transfers WHERE status<>'paired'
        """))

    def run(self, kind, digest, observations):
        self.db.execute('INSERT INTO import_batches VALUES (?,?,?,1,?)',
                        (self.batch, kind, digest, datetime.now(timezone.utc).isoformat()))
        for entity in LEDGER:
            self.allocate(entity)
        self.ids['categories'] = self.ids['tags']
        self.ledger()
        for code, findings in quicken.migration_checks(self.source).items():
            if isinstance(findings, list):
                self.db.executemany('INSERT INTO import_findings(batch_id,code,source_keys) VALUES(?,?,?)',
                                    ((self.batch, code, json.dumps(keys)) for keys in findings))
