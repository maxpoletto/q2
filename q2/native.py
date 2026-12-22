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
VERSION = 1
SCHEMA = Path(__file__).with_suffix('.sql').read_text('utf-8')


def _schema(db):
    return dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL "
                           "AND name NOT GLOB 'sqlite_*'"))


@lru_cache
def _expected_schema():
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript(SCHEMA)
        return _schema(db)


def validate(db):
    from .migrate import check_links
    if db.execute('PRAGMA application_id').fetchone()[0] != APPLICATION_ID:
        raise BackupError('Expected a native Q2 file')
    if db.execute('PRAGMA user_version').fetchone()[0] != VERSION:
        raise BackupError('Unsupported Q2 file version')
    if _schema(db) != _expected_schema() or not db.execute('SELECT id FROM file_info').fetchone():
        raise BackupError('Invalid Q2 schema or missing metadata')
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


def _sidecars(path):
    return any(os.path.lexists(str(path) + suffix) for suffix in ('-wal', '-shm', '-journal'))


@contextmanager
def open_file(path):
    path = Path(path).resolve(strict=True)
    if _sidecars(path):
        raise BackupError('Expected a standalone Q2 file')
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA mmap_size=268435456')
        db.execute('PRAGMA query_only=ON')
        db.row_factory = sqlite3.Row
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
        db.executescript('BEGIN;\n' + SCHEMA)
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
    for name, sql in _expected_schema().items():
        if sql.startswith('CREATE TABLE '):
            query = f'SELECT * FROM "{name}" ORDER BY rowid'
            if any(a != b for a, b in zip_longest(source.execute(query), copy.execute(query))):
                raise BackupError(f'Backup verification failed for {name}')


def backup(source, destination):
    """Backup and restore both create a verified, independent native file."""
    with open_file(source) as original, publication(destination, compare_to=original) as temp:
        with closing(sqlite3.connect(temp)) as target:
            _copy_pages(original, target)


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
        db.executescript(Path(__file__).with_name("register_views.sql").read_text('utf-8'))
    finally:
        db.execute("PRAGMA query_only=ON")
    return [dict(row) for row in db.execute("""
        SELECT date, CAST(account_id AS TEXT) account_id, CAST(position_id AS TEXT) position_id,
               measure, currency, unpack(value,value_scale) value, places, source, source_key
        FROM observations ORDER BY id
    """)]
