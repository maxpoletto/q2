"""Narrow, revision-checked changes to a native Q2 file."""

from contextlib import closing
import re
import sqlite3

from . import native
from .quicken import BackupError, opening_entries


class Conflict(Exception):
    """The tab's settings are stale."""


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch('[1-9][0-9]{0,18}', value) or int(value) >= 2**63:
        raise ValueError('Invalid record ID')
    return int(value)


def label(value, length):
    if value is None:
        return None
    if not isinstance(value, str) or not value.isprintable() or not 0 < len(value.strip()) <= length:
        raise ValueError('Invalid name')
    return value.strip()


def account(db, values):
    if set(values) != {'account','name','group'}:
        raise ValueError('Invalid account fields')
    key = identifier(values['account'])
    if not db.execute('SELECT 1 FROM accounts WHERE id=?', (key,)).fetchone():
        raise ValueError('No such account')
    name = label(values['name'], 160)
    group = label(values['group'], 100)
    if group:
        groups = {s.casefold():s for s, in db.execute('SELECT name FROM account_groups')}
        group = groups.get(group.casefold(), group)
        db.execute('INSERT OR IGNORE INTO account_groups VALUES(?)', (group,))
    db.execute('DELETE FROM account_settings WHERE account_id=?', (key,))
    if name or group:
        db.execute('INSERT INTO account_settings VALUES(?,?,?)', (key,name,group))


def review(db, action, values):
    if set(values) != {'entry'}:
        raise ValueError('Expected one transfer entry')
    key = identifier(values['entry'])
    if action == 'reopen':
        result = db.execute('DELETE FROM reviewed_transfers WHERE entry_id=?',(key,))
    else:
        if key not in native.unlinked_references(db) or key in opening_entries(db):
            raise ValueError('Expected an unlinked transfer reference')
        result = db.execute('INSERT OR IGNORE INTO reviewed_transfers VALUES(?)',(key,))
    if not result.rowcount:
        raise ValueError('Review state already set')


def transfer(db, action, values, version):
    if set(values) != {'entry','other'}:
        raise ValueError('Invalid transfer fields')
    pair = sorted(identifier(v) for v in values.values())
    if action == 'unlink':
        result = db.execute('DELETE FROM manual_transfers WHERE entry_id=? AND other_entry_id=?', pair)
        if not result.rowcount:
            raise ValueError('Only a manual link can be removed')
        return
    if version >= 4 and db.execute(
            'SELECT 1 FROM reviewed_transfers WHERE entry_id IN (?,?)',pair).fetchone():
        raise ValueError('Reopen the reviewed transfer before linking')
    if db.execute("""
        SELECT 1 FROM transfers WHERE entry_id IN (?,?) OR other_entry_id IN (?,?)
        UNION ALL
        SELECT 1 FROM manual_transfers WHERE entry_id IN (?,?) OR other_entry_id IN (?,?)
    """, pair * 4).fetchone():
        raise ValueError('Both entries must be available')
    if not native.compatible_pair(db,pair) or opening_entries(db).intersection(pair):
        raise ValueError('Incompatible transfer legs')
    db.execute('INSERT INTO manual_transfers VALUES(?,?)', pair)


def save(path, uuid, revision, action, values):
    if type(revision) is not int or revision < 0:
        raise ValueError('Invalid revision')
    if native._sidecars(path):
        raise BackupError('File in use')
    with closing(sqlite3.connect(path.as_uri() + '?mode=rw',uri=True,timeout=3)) as db, db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('BEGIN IMMEDIATE')
        version = native.check_schema(db)
        if version < 2 or db.execute('SELECT file_uuid FROM file_info').fetchone()[0] != uuid:
            raise BackupError('File changed')
        if db.execute('SELECT revision FROM edit_state').fetchone()[0] != revision:
            raise Conflict(native.settings(db))
        if action == 'account':
            account(db, values)
        elif action in ('link','unlink'):
            transfer(db,action,values,version)
        elif version >= 4 and action in ('review','reopen'):
            review(db,action,values)
        elif action == 'rates':
            db.executemany('INSERT OR REPLACE INTO ecb_rates VALUES(?,?,?,?)',values)
        elif version >= 3 and action in ('price','watch'):
            from . import history
            history.edit(db,action,values)
        elif version >= 3 and action in ('listing','feed'):
            from . import eod
            eod.edit(db,action,values)
        else:
            raise ValueError('Unknown operation')
        db.execute('UPDATE edit_state SET revision=revision+1')
        return native.settings(db)
