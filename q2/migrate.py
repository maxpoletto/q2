"""Translate the Quicken reader projection into normalized, fixed-point Q2 rows."""

from datetime import datetime, timezone
import json

from . import fixed, quicken, snapshot
from .quicken import BackupError


LEDGER = ('accounts', 'payees', 'actions', 'tags', 'downloads', 'transactions', 'entries')
INVESTMENTS = ('securities', 'security_ids', 'positions', 'lots', 'lot_changes',
               'lot_assignments', 'prices', 'price_details', 'security_splits', 'exchange_rates')
MONEY = set('''amount commission fees taxes withholding state_withholding cost_basis
               placeholder_target_balance placeholder_cost_basis initial_cost_basis
               latest_cost_basis before_cost_basis after_cost_basis after_position_cost_basis'''.split())
UNITS = set('''units placeholder_target_units placeholder_units_on_target_date
               placeholder_cost_basis_units initial_units latest_units before_units
               after_units after_position_units shares_per_contract'''.split())
DOMAINS = {**dict.fromkeys(MONEY, 0), **dict.fromkeys(UNITS, 1)}
EVENT_FIELDS = """position_id units commission cost_basis cost_basis_algorithm acquisition_date
                  numerator denominator tax_exempt placeholder_target_units
                  placeholder_units_on_target_date placeholder_cost_basis
                  placeholder_cost_basis_units""".split()
EVENTS = """SELECT t.*, t.id transaction_id, r.investment_action
    FROM transactions t LEFT JOIN register r ON r.id=t.id
    WHERE t.entity='InvestmentTransaction' OR """ + ' OR '.join(
        f't.{name} IS NOT NULL' for name in EVENT_FIELDS)


def scales_for(source):
    scales = [8, 8]
    for entity in LEDGER + INVESTMENTS:
        fields = [c[1] for c in source.execute(f'PRAGMA table_info({entity})') if c[1] in DOMAINS]
        if fields:
            for row in source.execute(f"SELECT id,{','.join(fields)} FROM {entity}"):
                for name in fields:
                    if row[name] is not None:
                        try:
                            _, scale = fixed.coefficient(quicken.decimal_value(row[name]))
                        except (ValueError, BackupError) as exc:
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


def check_links(db):
    leftover = db.execute("""
        WITH RECURSIVE tree(id) AS (
            SELECT id FROM categories WHERE parent_id IS NULL
            UNION ALL SELECT c.id FROM categories c JOIN tree ON c.parent_id=tree.id
        )
        SELECT id FROM categories EXCEPT SELECT id FROM tree LIMIT 1
    """).fetchone()
    if leftover:
        raise BackupError('Category cycle or missing parent')
    if db.execute("""
        SELECT entry_id FROM (
            SELECT entry_id FROM transfers
            UNION ALL SELECT other_entry_id FROM transfers
            UNION ALL SELECT entry_id FROM transfer_references
        ) GROUP BY entry_id HAVING count(*) > 1 LIMIT 1
    """).fetchone():
        raise BackupError('Transfer leg used more than once')
    targets = set(LEDGER + INVESTMENTS) - {'exchange_rates'}
    targets.update(('categories', 'fx_quotes'))
    for (target,) in db.execute('SELECT DISTINCT native_table FROM source_records'):
        if target not in targets or db.execute(f"""
            SELECT 1 FROM source_records s LEFT JOIN {target} t ON t.id=s.native_id
            WHERE s.native_table=? AND t.id IS NULL LIMIT 1
        """, (target,)).fetchone():
            raise BackupError('Broken source record mapping')


def check_counts(source, db, observations):
    """Account for every source key, both transfer legs and derived links."""
    def count(query):
        return source.execute(f'SELECT count(*) FROM {query}').fetchone()[0]

    expected = {
        'source_records': sum(count(name) for name in LEDGER + INVESTMENTS),
        'entry_tags': count('entry_tags'),
        'download_matches': count('transactions WHERE download_id IS NOT NULL'),
        'transfers': count("transfers WHERE status='paired' AND entry_id<other_entry_id"),
        'transfer_references': count("transfers WHERE status<>'paired'"),
        'investment_events': count(f'({EVENTS})'),
        'observations': len(observations),
    }
    for name, size in expected.items():
        if size != db.execute(f'SELECT count(*) FROM {name}').fetchone()[0]:
            raise BackupError(f'Incomplete import of {name}')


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
                if entity == 'exchange_rates':
                    target = 'fx_quotes'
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
        pairs = [name.removesuffix('_scale') for name in names if name.endswith('_scale')]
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
                    for key in pairs:
                        number = values[key]
                        if number is not None:
                            number = quicken.decimal_value(number)
                        values[key], values[key + '_scale'] = fixed.coefficient(number)
                except (ValueError, KeyError, BackupError) as exc:
                    source_id = dict(row).get('id', dict(row).get('entry_id'))
                    raise BackupError(f"{target}.{key} at source ID {source_id}: {exc}") from exc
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

    def investments(self):
        self.ids['fx_quotes'] = self.ids['exchange_rates']
        for name in INVESTMENTS:
            target = 'fx_quotes' if name == 'exchange_rates' else name
            self.insert(target, self.source.execute(f'SELECT * FROM {name}'))
        self.insert('investment_events', self.source.execute(EVENTS))

    def evidence(self, observations):
        for obs in observations:
            account, position = obs['account_id'], obs['position_id']
            try:
                value, scale = fixed.coefficient(obs['value'])
            except ValueError as exc:
                raise BackupError(f"Observation at source ID {obs['source_key']}: {exc}") from exc
            self.db.execute("""
                INSERT INTO observations(batch_id,source,source_key,date,measure,account_id,
                  position_id,currency,places,original_account_id,original_position_id,value,value_scale)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (self.batch,obs['source'],obs['source_key'],obs['date'],obs['measure'],
                  self.ids['accounts'].get(int(account)) if account else None,
                  self.ids['positions'].get(int(position)) if position else None,
                  obs['currency'],obs['places'],account,position,value,scale))

    def run(self, kind, digest, observations):
        self.db.execute('INSERT INTO import_batches VALUES (?,?,?,1,?)',
                        (self.batch, kind, digest, datetime.now(timezone.utc).isoformat()))
        for entity in LEDGER + INVESTMENTS:
            self.allocate(entity)
        self.ids['categories'] = self.ids['tags']
        self.ledger()
        self.investments()
        self.evidence(observations)
        data = snapshot.snapshot(self.source, observations)
        for finding in data["findings"]["rows"]:
            self.db.execute('INSERT INTO import_findings(batch_id,code,source_keys) VALUES(?,?,?)',
                            (self.batch, finding[1], json.dumps(finding[2:])))
        for code, findings in data["checks"].items():
            if isinstance(findings, list):
                self.db.executemany('INSERT INTO import_findings(batch_id,code,source_keys) VALUES(?,?,?)',
                                    ((self.batch, code, json.dumps(keys)) for keys in findings))
