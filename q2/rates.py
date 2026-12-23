"""Opt-in public reference rates. No account or currency parameters."""

from datetime import date
import re
from urllib.request import urlopen
from xml.etree import ElementTree

from .fixed import coefficient

FEED = 'https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml'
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
    seen = {'EUR'}
    rows = []
    for quote in table:
        code, text = quote.get('currency',''), quote.get('rate','')
        if (quote.tag != CUBE or not re.fullmatch('[A-Z]{3}',code) or code in seen or
                not re.fullmatch(r'[0-9]{1,18}(?:\.[0-9]{1,18})?', text)):
            raise ValueError('Invalid rate or duplicate currency')
        number, scale = coefficient(text)
        if number <= 0:
            raise ValueError('Expected positive rates')
        seen.add(code)
        rows.append((day,code,number,scale))
    return rows


def fetch():
    with urlopen(FEED, timeout=8) as response:
        return parse(response.read(LIMIT + 1))
