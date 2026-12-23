"""Opt-in public reference rates. No account or currency parameters."""

from datetime import date
from functools import lru_cache
from io import BytesIO
import re
from urllib.request import urlopen
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
import zlib

from .fixed import coefficient

FEED = 'https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml'
HISTORY = 'https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip'
LIMIT = 64 * 1024
CUBE = '{http://www.ecb.int/vocabulary/2002-08-01/eurofxref}Cube'


def parse(data):
    if len(data) > LIMIT or b'<!' in data or b'\0' in data:
        raise ValueError('Invalid reference table')
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise ValueError('Unreadable reference table') from exc
    table, = root.findall(f'{CUBE}/{CUBE}')
    day = table.get('time','')
    parsed = date.fromisoformat(day)
    if day != parsed.isoformat() or parsed > date.today() or not len(table):
        raise ValueError('Invalid reference date or empty table')
    if any(quote.tag != CUBE for quote in table):
        raise ValueError('Invalid rate element')
    return _rows(day, ((q.get('currency',''),q.get('rate','')) for q in table))


def _rows(day, quotes):
    seen = {'EUR'}
    rows = []
    for code, text in quotes:
        if (not re.fullmatch('[A-Z]{3}',code) or code in seen or
                not re.fullmatch(r'[0-9]{1,18}(?:\.[0-9]{1,18})?', text)):
            raise ValueError('Invalid rate or duplicate currency')
        number, scale = coefficient(text)
        if number <= 0:
            raise ValueError('Expected positive rates')
        seen.add(code)
        rows.append((day,code,number,scale))
    if not rows:
        raise ValueError('Empty rate table')
    return rows


def fetch():
    with urlopen(FEED, timeout=8) as response:
        return parse(response.read(LIMIT + 1))


@lru_cache(maxsize=1)
def history(today):
    """Cache the public CSV in memory for the day. Parse amounts only on demand."""
    limit = 4 * 1024 * 1024
    with urlopen(HISTORY, timeout=8) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Oversized rate archive')
    try:
        with ZipFile(BytesIO(data)) as archive:
            member, = archive.infolist()
            if member.filename != 'eurofxref-hist.csv' or member.file_size > 2 * limit:
                raise ValueError('Unexpected rate archive')
            lines = archive.read(member).decode('ascii').splitlines()
    except (BadZipFile, RuntimeError, zlib.error) as exc:
        raise ValueError('Damaged rate archive') from exc
    if not lines or not lines[0].startswith('Date,'):
        raise ValueError('Missing rate header')
    codes = lines[0].removesuffix(',').split(',')[1:]
    if len(set(codes)) != len(codes):
        raise ValueError('Duplicate currency')
    days = {}
    for line in lines[1:]:
        day, _, values = line.partition(',')
        if day in days or date.fromisoformat(day).isoformat() != day or day > today:
            raise ValueError('Invalid rate date')
        days[day] = values.removesuffix(',')
    return codes,days


def fetch_on(day):
    codes,days = history(date.today().isoformat())
    if day not in days:
        return []
    pairs = zip(codes, days[day].split(','), strict=True)
    return _rows(day, ((code,value) for code,value in pairs if value != 'N/A'))


def interval(start, end, wanted):
    """Include one preceding publication to price an opening weekend."""
    codes,days = history(date.today().isoformat())
    earlier = max((day for day in days if day<start),default=start)
    publications = {}
    for day,values in sorted(days.items()):
        if earlier <= day <= end:
            pairs = zip(codes,values.split(','),strict=True)
            table = _rows(day, ((code,value) for code,value in pairs if value!='N/A'))
            publications[day] = {code:(n,scale) for _,code,n,scale in table if code in wanted}
    if not publications:
        raise ValueError('No publications for this interval')
    return publications
