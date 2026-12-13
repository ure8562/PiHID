"""Run on the Pi: python3 -m unittest test_reports -v. No USB writes."""
import struct
import fcntl
import io
import tempfile
import unittest
from unittest.mock import patch

import mouse
from relay_mouse import Reports, RelayOutput
import ssh_bridge


class ReportTests(unittest.TestCase):
    def test_all_buttons_down_and_up(self):
        for code, mask in ((272, 1), (273, 2), (274, 4), (275, 8), (276, 16)):
            with self.subTest(code=code):
                reports = Reports()
                reports.feed(1, code, 1)
                self.assertEqual(reports.feed(0, 0, 0), [bytes([mask, 0, 0, 0])])
                reports.feed(1, code, 0)
                self.assertEqual(reports.feed(0, 0, 0), [bytes(4)])

    def test_drag_and_combined_buttons(self):
        reports = Reports()
        reports.feed(1, 272, 1)
        reports.feed(1, 274, 1)
        reports.feed(2, 0, 300)
        reports.feed(2, 1, -200)
        actual = [struct.unpack('Bbbb', p) for p in reports.feed(0, 0, 0)]
        self.assertTrue(all(p[0] == 5 for p in actual))
        self.assertEqual(sum(p[1] for p in actual), 300)
        self.assertEqual(sum(p[2] for p in actual), -200)
        self.assertEqual(reports.feed(0, 0, 0), [])

    def test_wheel_does_not_duplicate_high_resolution_events(self):
        reports = Reports()
        reports.feed(2, 8, -1)
        reports.feed(2, 11, -120)
        self.assertEqual(reports.feed(0, 0, 0), [b'\x00\x00\x00\xff'])

    def test_lost_events_stop_instead_of_sticking_button(self):
        with self.assertRaises(RuntimeError):
            Reports().feed(0, 3, 0)

    def test_packet_boundaries(self):
        self.assertEqual(mouse.packet(31, -127, 127, -127), b'\x1f\x81\x7f\x81')
        for kwargs in ({'buttons': 32}, {'buttons': -1}, {'wheel': 128}, {'dx': -128}):
            with self.assertRaises(ValueError):
                mouse.packet(**kwargs)


class SharedOutputTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = self.directory.name + '/lock'
        self.first = open(self.path, 'a')
        self.second = open(self.path, 'a')
        self.addCleanup(self.first.close)
        self.addCleanup(self.second.close)
        self.output = RelayOutput(self.first, 99)
        self.send = patch('mouse.send').start()
        self.addCleanup(patch.stopall)

    def test_idle_movement_does_not_block_ma(self):
        self.output.emit([mouse.packet(dx=1)], 0)
        fcntl.flock(self.second, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertFalse(self.output.locked)

    def test_drag_excludes_ma_until_release(self):
        self.output.emit([mouse.packet(buttons=1)], 1)
        with self.assertRaises(BlockingIOError):
            fcntl.flock(self.second, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.output.emit([mouse.packet()], 0)
        fcntl.flock(self.second, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_conflicting_gesture_is_discarded_not_replayed(self):
        fcntl.flock(self.second, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.output.emit([mouse.packet(buttons=4)], 4)
        fcntl.flock(self.second, fcntl.LOCK_UN)
        self.output.emit([mouse.packet(buttons=4, dx=10)], 4)
        self.output.emit([mouse.packet()], 0)
        self.send.assert_not_called()
        self.output.emit([mouse.packet(dx=3)], 0)
        self.send.assert_called_once_with(99, mouse.packet(dx=3))

    def test_shutdown_releases_held_button(self):
        self.output.emit([mouse.packet(buttons=16)], 16)
        self.output.close()
        self.send.assert_called_with(99, mouse.packet())
        fcntl.flock(self.second, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_idle_shutdown_does_not_release_an_ma_button(self):
        fcntl.flock(self.second, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.output.close()
        self.send.assert_not_called()

    def test_bridge_reserves_output_before_ready_without_input_on_cancel(self):
        def printed(value, **kwargs):
            if value == 'READY':
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(self.second, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with patch.dict('os.environ', SSH_ORIGINAL_COMMAND='ma-hid-click'), \
                patch('mouse.LOCK_PATH', self.path), \
                patch('mouse.status', return_value={'state': 'configured', 'protocol': '2', 'report_length': '4'}), \
                patch('ssh_bridge.signal.signal'), \
                patch('ssh_bridge.select.select', return_value=([1], [], [])), \
                patch('ssh_bridge.sys.stdin', io.StringIO('CANCEL\n')), \
                patch('builtins.print', side_effect=printed):
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                ssh_bridge.main()
        self.send.assert_not_called()
        fcntl.flock(self.second, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_click_failure_still_releases_button(self):
        with patch('mouse.time.sleep', side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                mouse.click_report(99)
        self.assertEqual(self.send.call_count, 2)
        self.send.assert_called_with(99, mouse.packet())


if __name__ == '__main__':
    unittest.main()
