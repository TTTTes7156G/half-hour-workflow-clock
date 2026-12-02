from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import Mock

from clock import hold_for, next_slot, parse_slot, reserve, slot_is_open, utc_text


class ClockTests(TestCase):
    def test_daytime_slots(self):
        now = datetime.fromisoformat('2030-04-03T08:06:59+09:00')
        first = next_slot(now)
        self.assertEqual(utc_text(first), '2030-04-02T23:07:00Z')
        slots = [first]
        for _ in range(27):
            slots.append(next_slot(slots[-1]))
        self.assertEqual(utc_text(slots[-1]), '2030-04-03T12:37:00Z')
        self.assertEqual(next_slot(slots[-1]) - slots[-1], timedelta(hours=10, minutes=30))
        self.assertEqual({utc_text(slot)[14:16] for slot in slots}, {'07', '37'})

    def test_hold_uses_job_wait_for_daytime_and_overnight(self):
        day = parse_slot('2030-04-03T11:07:00Z')
        night = parse_slot('2030-04-03T12:37:00Z')
        self.assertEqual(hold_for(day, next_slot(day)), 'half-hour')
        self.assertEqual(hold_for(night, next_slot(night)), 'overnight')
        self.assertEqual(hold_for(night, night + timedelta(minutes=6)), 'immediate')

    def test_invalid_utc_slot(self):
        for value in ('2030-04-03T11:01:00Z', '2030-04-03T15:07:00Z',
                      '2030-04-03T11:07:01Z', '2030-04-03T11:07:00+00:00'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_slot(value)

    def test_late_job_does_not_deliver_in_the_next_slot(self):
        due = parse_slot('2030-04-03T11:07:00Z')
        self.assertTrue(slot_is_open(due + timedelta(minutes=22), due))
        self.assertFalse(slot_is_open(due + timedelta(minutes=23), due))
        self.assertFalse(slot_is_open(due - timedelta(seconds=1), due))

    def test_only_one_reservation_for_a_waiting_slot(self):
        now = parse_slot('2030-04-03T11:07:00Z')
        due = next_slot(now)
        scheduled = {'id': 2, 'display_title': f'Clock {utc_text(due)}', 'status': 'waiting'}
        api = Mock()
        api.recent_runs.return_value = [scheduled]
        self.assertFalse(reserve(api, now, due, 1))
        api.dispatch.assert_not_called()

    def test_a_staged_reservation_excludes_its_own_run(self):
        now = parse_slot('2030-04-03T11:07:00Z')
        due = next_slot(now)
        current = {'id': 2, 'display_title': f'Clock {utc_text(due)}', 'status': 'in_progress'}
        api = Mock()
        api.recent_runs.return_value = [current]
        self.assertTrue(reserve(api, now, due, 2))
        api.dispatch.assert_called_once_with(operation='tick', at=utc_text(due), hold='half-hour')
