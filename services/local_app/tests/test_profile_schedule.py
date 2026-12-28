import unittest
from datetime import datetime,timezone
from aiec.profile_schedule import next_slot,latest_due,skipped_slots,validate_schedule
from aiec.store import Failure

def at(value):return datetime.fromisoformat(value.replace('Z','+00:00'))

class ProfileCalendarTests(unittest.TestCase):
    def test_daily_gap_is_skipped_and_fold_runs_only_first_occurrence(self):
        schedule=dict(frequency='daily',time_zone='America/New_York',local_time='02:30')
        self.assertEqual(next_slot(at('2026-03-08T06:45:00Z'),schedule),at('2026-03-09T06:30:00Z'))
        schedule['local_time']='01:30'
        self.assertEqual(next_slot(at('2026-11-01T05:00:00Z'),schedule),at('2026-11-01T05:30:00Z'))
        self.assertEqual(next_slot(at('2026-11-01T05:45:00Z'),schedule),at('2026-11-02T06:30:00Z'))
        self.assertEqual(latest_due(at('2026-11-01T06:45:00Z'),schedule,at('2026-10-31T00:00:00Z')),at('2026-11-01T05:30:00Z'))

    def test_weekly_gap_can_skip_to_the_following_week_and_cross_year(self):
        schedule=dict(frequency='weekly',time_zone='America/New_York',local_time='02:30',weekdays=[7])
        self.assertEqual(next_slot(at('2026-03-02T12:00:00Z'),schedule),at('2026-03-15T06:30:00Z'))
        schedule=dict(frequency='weekly',time_zone='UTC',local_time='09:00',weekdays=[1,3])
        self.assertEqual(next_slot(at('2026-12-31T10:00:00Z'),schedule),at('2027-01-04T09:00:00Z'))

    def test_hourly_wall_clock_fold_is_not_executed_twice_and_catchup_is_exact(self):
        schedule=dict(frequency='hourly',time_zone='America/New_York',local_time='00:30')
        self.assertEqual(next_slot(at('2026-11-01T05:45:00Z'),schedule),at('2026-11-01T07:30:00Z'))
        self.assertEqual(skipped_slots(at('2026-11-01T04:30:00Z'),at('2026-11-01T07:30:00Z'),schedule),2)
        schedule=dict(frequency='hourly',time_zone='Asia/Shanghai',local_time='00:15')
        lower=at('2026-10-30T01:15:00Z');latest=latest_due(at('2026-10-30T05:14:59Z'),schedule,lower)
        self.assertEqual(latest,at('2026-10-30T04:15:00Z'));self.assertEqual(skipped_slots(lower,latest,schedule),3)
        self.assertIsNone(latest_due(at('2026-10-30T00:00:00Z'),schedule,lower))

    def test_invalid_or_ignored_settings_are_rejected_without_guessing(self):
        for schedule in [dict(frequency='manual',time_zone='UTC',local_time='12:00'),dict(frequency='hourly',time_zone='UTC',local_time='12:30'),dict(frequency='weekly',time_zone='UTC',local_time='09:00',weekdays=[]),dict(frequency='weekly',time_zone='UTC',local_time='09:00',weekdays=[1,1]),dict(frequency='daily',time_zone='not/a/zone',local_time='09:00')]:
            with self.subTest(schedule=schedule),self.assertRaises(Failure):validate_schedule(schedule)
        self.assertEqual(validate_schedule(dict(frequency='manual',time_zone='UTC')).key,'UTC')
