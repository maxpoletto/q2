"""Create, recognize and publish standalone Q2 files without overwriting data."""

from contextlib import contextmanager, closing
from datetime import datetime, timezone
from functools import lru_cache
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
    if db.execute('PRAGMA application_id').fetchone()[0] != APPLICATION_ID:
        raise BackupError('Expected a native Q2 file')
    if db.execute('PRAGMA user_version').fetchone()[0] != VERSION:
        raise BackupError('Unsupported Q2 file version')
    if _schema(db) != _expected_schema() or not db.execute('SELECT id FROM file_info').fetchone():
        raise BackupError('Invalid Q2 schema or missing metadata')
    if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
        raise BackupError('Q2 file failed integrity check')
    if db.execute('PRAGMA foreign_key_check').fetchone():
        raise BackupError('Broken Q2 foreign key')


@contextmanager
def open_file(path):
    path = Path(path).resolve(strict=True)
    if any(Path(str(path) + suffix).exists() for suffix in ('-wal', '-journal')):
        raise BackupError('Expected a standalone Q2 file')
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA query_only=ON')
        db.row_factory = sqlite3.Row
        try:
            validate(db)
        except sqlite3.Error as exc:
            raise BackupError('Damaged Q2 file') from exc
        yield db


@contextmanager
def publication(destination):
    """Link the verified file into place. A competing creator always wins."""
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    fd, filename = tempfile.mkstemp(dir=destination.parent, prefix='.q2-', suffix='.tmp')
    os.close(fd)
    temp = Path(filename)
    try:
        yield temp
        with open_file(temp):
            pass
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


def import_file(source, destination, references=None):
    from hashlib import file_digest
    from . import evidence, migrate, snapshot

    with Path(source).open('rb') as stream:
        digest = file_digest(stream, 'sha256').hexdigest()
    with snapshot.open_source(source) as (reader, observations, kind):
        reader.row_factory = sqlite3.Row
        if references:
            observations.extend(evidence.report(references))
        scales = migrate.scales_for(reader)

        def populate(db):
            try:
                migrate.Migration(reader, db, scales).run(kind, digest, observations)
            except sqlite3.IntegrityError as exc:
                raise BackupError(f'Invalid source relationship or field. {exc}') from exc

        _create(destination, scales, populate)
