from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from q2 import native, edits, rates
from q2.snapshot import load


FEED = b"""<?xml version="1.0"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"
 xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
 <Cube><Cube time="2025-02-21">
   <Cube currency="USD" rate="1.0400"/>
   <Cube currency="JPY" rate="156.41"/>
 </Cube></Cube>
</gesmes:Envelope>"""


class RatesTests(unittest.TestCase):
    def test_public_request_and_exact_storage(self):
        with patch('q2.rates.urlopen',return_value=BytesIO(FEED)) as get:
            rows = rates.fetch()
        get.assert_called_once_with(rates.FEED, timeout=8)
        self.assertEqual(rows,[('2025-02-21','USD',104,2), ('2025-02-21','JPY',15641,2)])
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'rates.q2'
            native.create(path)
            state = load(path)['settings']
            for revision in range(2):
                state = edits.save(path,state['uuid'],revision,'rates',rows)
            self.assertEqual(len(state['rates']),2)
            self.assertIn(['2025-02-21','EUR','USD','1.04','ECB'],state['rates'])
            backup = path.with_suffix('.copy')
            native.backup(path,backup)
            self.assertEqual(load(backup)['settings'],state)

    def test_invalid_tables_are_rejected_whole(self):
        for data in [b'', b'x'*70000,b'<!DOCTYPE foo>'+FEED,
                     FEED.replace(b'2025',b'2999'),FEED.replace(b'JPY',b'USD'),
                     FEED.replace(b'JPY',b'EUR'),FEED.replace(b'1.0400',b'-1'),
                     FEED.replace(b'1.0400',b'0'), FEED.replace(b'rate=',b'other='),
                     FEED.replace(b'Cube',b'Other'),FEED.replace(b'USD',b'XXXZ')]:
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                rates.parse(data)
