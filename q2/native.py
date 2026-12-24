"""Create, recognize and publish standalone Q2 files without overwriting data."""

from contextlib import contextmanager, closing
from datetime import datetime, timezone
from functools import lru_cache
from itertools import zip_longest
import os
from pathlib import Path
import sqlite3
import tempfile
from uuid import uuid4

from .quicken import BackupError

APPLICATION_ID = int.from_bytes(b'Q2DB', 'big')
VERSION = 4
SCHEMA = Path(__file__).with_suffix('.sql').read_text('utf-8')
EXTENSION = Path(__file__).with_name('edits.sql').read_text('utf-8')
HISTORY = Path(__file__).with_name('history.sql').read_text('utf-8')
REVIEWS = Path(__file__).with_name('reviews.sql').read_text('utf-8')


def schema(version):
    return '\n'.join((SCHEMA, EXTENSION, HISTORY, REVIEWS)[:version])


def _schema(db):
    return dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL "
                           "AND name NOT GLOB 'sqlite_*'"))


@lru_cache
def _expected_schema(version):
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript(schema(version))
        return _schema(db)


def check_schema(db):
    if db.execute('PRAGMA application_id').fetchone()[0] != APPLICATION_ID:
        raise BackupError('Expected a native Q2 file')
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if version not in (1,2,3,4):
        raise BackupError('Unsupported Q2 file version')
    if _schema(db) != _expected_schema(version) or not db.execute('SELECT id FROM file_info').fetchone():
        raise BackupError('Invalid Q2 schema or missing metadata')
    if version >= 2 and not db.execute('SELECT id FROM edit_state').fetchone():
        raise BackupError('Missing edit revision')
    return version


def settings(db):
    version = db.execute('PRAGMA user_version').fetchone()[0]
    result = dict(version=version, uuid=db.execute('SELECT file_uuid FROM file_info').fetchone()[0],
                  revision=0, groups=[], accounts={}, links=[], rates=[], reviewed=[])
    if version >= 2:
        from .fixed import display
        result['revision'] = db.execute('SELECT revision FROM edit_state').fetchone()[0]
        result['groups'] = [name for name, in db.execute('SELECT name FROM account_groups ORDER BY name')]
        result['accounts'] = {str(key): dict(name=name, group=group) for key,name,group in
                              db.execute('SELECT * FROM account_settings')}
        result['links'] = [[str(a),str(b)] for a,b in db.execute('SELECT * FROM manual_transfers')]
        result['rates'] = [[day,'EUR',code,display(rate,scale),'ECB'] for day,code,rate,scale in
                           db.execute('SELECT * FROM ecb_rates ORDER BY quote_date,currency')]
    if version >= 4:
        result['reviewed'] = [str(key) for key, in db.execute(
            'SELECT entry_id FROM reviewed_transfers ORDER BY entry_id')]
    return result


def unlinked_references(db):
    """Manual links mask imported references until the user unlinks them."""
    linked = {key for pair in db.execute('SELECT entry_id,other_entry_id FROM manual_transfers')
              for key in pair}
    return {key for key, in db.execute('SELECT entry_id FROM transfer_references')} - linked


def compatible_pair(db, pair):
    rows = db.execute("""
        SELECT t.account_id, a.currency, e.amount
        FROM main.entries e JOIN main.transactions t ON t.id=e.transaction_id
        JOIN main.accounts a ON a.id=t.account_id
        WHERE e.id IN (?,?) AND t.kind IN ('cash','investment') AND e.amount IS NOT NULL
    """, pair).fetchall()
    if len(rows) != 2:
        return False
    (first, left, x), (second, right, y) = rows
    return first != second and x*y < 0 and (left != right or x == -y)


def validate(db):
    from .migrate import check_links
    version = check_schema(db)
    # SQLite 3.46 skips CHECK violations in a read-only database. Validate
    # the same pages in memory without ever opening the input for writing.
    with closing(sqlite3.connect(':memory:')) as check:
        check.execute('PRAGMA trusted_schema=OFF')
        check.execute('PRAGMA temp_store=MEMORY')
        db.backup(check)
        if check.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise BackupError('Q2 file failed integrity check')
    if db.execute('PRAGMA foreign_key_check').fetchone():
        raise BackupError('Broken Q2 foreign key')
    check_links(db)
    if version >= 2 and db.execute("""
        SELECT 1 FROM (
            SELECT entry_id FROM transfers UNION ALL SELECT other_entry_id FROM transfers
            UNION ALL SELECT entry_id FROM manual_transfers
            UNION ALL SELECT other_entry_id FROM manual_transfers
        ) GROUP BY entry_id HAVING count(*) > 1
    """).fetchone():
        raise BackupError('Transfer leg used more than once')
    if version >= 2:
        for pair in db.execute('SELECT entry_id,other_entry_id FROM manual_transfers'):
            if not compatible_pair(db,pair):
                raise BackupError('Incompatible manual transfer')
    if version >= 4:
        reviewed = {key for key, in db.execute('SELECT entry_id FROM reviewed_transfers')}
        # Prior versions allowed reviews on nonzero opening balances.
        # Retain those decisions even though the check no longer appears.
        if reviewed and not reviewed <= unlinked_references(db):
            raise BackupError('Invalid transfer review')


def _sidecars(path):
    return any(os.path.lexists(str(path) + suffix) for suffix in ('-wal', '-shm', '-journal'))


@contextmanager
def open_file(path):
    path = Path(path).resolve(strict=True)
    if _sidecars(path):
        raise BackupError('Expected a standalone Q2 file')
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA mmap_size=268435456')
        db.execute('PRAGMA query_only=ON')
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        try:
            validate(db)
        except sqlite3.Error as exc:
            raise BackupError('Damaged Q2 file') from exc
        yield db


@contextmanager
def publication(destination, *, compare_to=None):
    """Link the verified file into place. A competing creator always wins."""
    destination = Path(destination)
    if os.path.lexists(destination) or _sidecars(destination):
        raise FileExistsError(destination)
    fd, filename = tempfile.mkstemp(dir=destination.parent, prefix='.q2-', suffix='.tmp')
    os.close(fd)
    temp = Path(filename)
    try:
        yield temp
        with open_file(temp) as verified:
            if compare_to is not None:
                _compare_tables(compare_to, verified)
        if _sidecars(destination):
            raise FileExistsError(destination)
        os.link(temp, destination)
    finally:
        temp.unlink(missing_ok=True)


def _create(path, scales, populate=None):
    with publication(path) as temp, closing(sqlite3.connect(temp)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA synchronous=FULL')
        db.executescript('BEGIN;\n' + schema(VERSION))
        db.execute(f'PRAGMA application_id={APPLICATION_ID}')
        db.execute(f'PRAGMA user_version={VERSION}')
        db.execute('INSERT INTO file_info VALUES (1,?,?,?,?)',
                   (str(uuid4()), datetime.now(timezone.utc).isoformat(), *scales))
        if populate:
            db.execute('PRAGMA defer_foreign_keys=ON')
            populate(db)
        db.commit()


def create(path):
    _create(path, (8, 8))


def _copy_pages(source, target):
    source.backup(target)


def _compare_tables(source, copy):
    """Compare every table in stable row order without loading it into memory."""
    for name, sql in _expected_schema(source.execute('PRAGMA user_version').fetchone()[0]).items():
        if sql.startswith('CREATE TABLE '):
            order = 'series_id,day' if name == 'market_points' else 'rowid'
            query = f'SELECT * FROM "{name}" ORDER BY {order}'
            if any(a != b for a, b in zip_longest(source.execute(query), copy.execute(query))):
                raise BackupError(f'Backup verification failed for {name}')


def backup(source, destination):
    """Backup and restore both create a verified, independent native file."""
    with open_file(source) as original, publication(destination, compare_to=original) as temp:
        with closing(sqlite3.connect(temp)) as target:
            _copy_pages(original, target)


def upgrade(source, destination):
    """Publish a verified current copy and keep the original file intact."""
    with open_file(source) as original, publication(destination, compare_to=original) as temp:
        version = original.execute('PRAGMA user_version').fetchone()[0]
        if version == VERSION:
            raise BackupError('Already at the latest Q2 version')
        with closing(sqlite3.connect(temp)) as target:
            _copy_pages(original, target)
            changes = schema(VERSION).removeprefix(schema(version))
            target.executescript('BEGIN;\n' + changes + f'\nPRAGMA user_version={VERSION}; COMMIT;')


def import_file(source, destination, references=None):
    from hashlib import file_digest
    from . import evidence, migrate, snapshot

    with Path(source).open('rb') as stream:
        digest = file_digest(stream, 'sha256').hexdigest()
    with snapshot.open_source(source) as (reader, observations, kind):
        if kind == 'native':
            raise BackupError('Use backup to copy a native Q2 file')
        reader.row_factory = sqlite3.Row
        if references:
            observations.extend(evidence.report(references))
        scales = migrate.scales_for(reader)

        def populate(db):
            migrate.Migration(reader, db, scales).run(kind, digest, observations)
            migrate.check_counts(reader, db, observations)

        try:
            _create(destination, scales, populate)
        except sqlite3.IntegrityError as exc:
            raise BackupError(f'Invalid source relationship or field. {exc}') from exc


def register_views(db):
    """Expose exact decimal strings to the same read queries as the Quicken adapter."""
    from .fixed import display
    money, units = db.execute("SELECT money_scale,unit_scale FROM file_info").fetchone()
    db.create_function("money", 1, lambda x: display(x, money), deterministic=True)
    db.create_function("quantity", 1, lambda x: display(x, units), deterministic=True)
    db.create_function("unpack", 2, display, deterministic=True)
    # The file stays mode=ro. Allow writes to in-memory temp solely for these views.
    db.execute("PRAGMA query_only=OFF")
    try:
        # executescript can commit a pending read transaction. Keep the same
        # snapshot for validation, preferences and all register queries.
        sql = Path(__file__).with_name("register_views.sql").read_text('utf-8')
        statement = ''
        for line in sql.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                db.execute(statement)
                statement = ''
    finally:
        db.execute("PRAGMA query_only=ON")
    return [dict(row) for row in db.execute("""
        SELECT date, CAST(account_id AS TEXT) account_id, CAST(position_id AS TEXT) position_id,
               measure, currency, unpack(value,value_scale) value, places, source, source_key
        FROM observations ORDER BY id
    """)]
