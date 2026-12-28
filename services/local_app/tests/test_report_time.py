import unittest
from aiec.report_time import stamp,window,shift
from aiec.store import Failure


class ReportTimeTests(unittest.TestCase):
    def test_shift_preserves_nanosecond_and_equivalent_offsets(self):
        source=dict(time_zone='UTC',market='fictional',start='2026-11-01T08:00:00.000000001+08:00',end='2026-11-01T00:00:01.000000002Z')
        result=shift(source,'2026-11-01T01:00:00Z','2026-11-01T00:00:00.123456Z')
        self.assertEqual(result,dict(time_zone='UTC',market='fictional',start='2026-11-01T00:59:59.876544001Z',end='2026-11-01T01:00:00.876544002Z'))
        self.assertEqual(stamp('2026-11-01T08:00:00.000000001+08:00'),stamp(source['start']))
    def test_unknown_offset_invalid_calendar_and_reversed_window_rejected(self):
        for value in ['2026-11-01T00:00:00-00:00','not-a-date','2026-02-30T00:00:00Z']:
            with self.assertRaises(Failure):stamp(value)
        with self.assertRaises(Failure):window(dict(time_zone='UTC',market='fictional',start='2026-11-02T00:00:00Z',end='2026-11-01T00:00:00Z'))
