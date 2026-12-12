import ctypes
import threading
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import power_status
from test_widget import load_widget_module


class PowerStatusTests(unittest.TestCase):
    def test_windows_power_status_pauses_on_battery_or_saver(self):
        def system_status(out):
            status = ctypes.cast(out, ctypes.POINTER(power_status.SystemPowerStatus)).contents
            status.ac_line_status = ac
            status.system_status_flag = saver
            return success

        with patch.object(power_status.ctypes.windll.kernel32, 'GetSystemPowerStatus', system_status):
            for ac, saver, success, pause in (
                (1, 0, True, False), (0, 0, True, True), (1, 1, True, True),
                (255, 0, True, False), (255, 1, True, True), (0, 0, False, False),
            ):
                with self.subTest(ac=ac, saver=saver, success=success):
                    self.assertEqual(power_status.should_pause_for_power(), pause)

    def test_power_transition_stops_work_and_resumes_with_a_fresh_client(self):
        module = load_widget_module()
        power_paused = Mock(return_value=True)
        codex_open = Mock(return_value=True)
        first_client, resumed_client = Mock(), Mock()
        client_factory = Mock(side_effect=[first_client, resumed_client])
        request_started = threading.Event()
        request = Mock(side_effect=lambda *args: request_started.set())
        left, top, _, _ = module.Widget.work_area()
        position = (left + 100, top + 100)
        settings = {'placement': 'custom', 'x': position[0], 'y': position[1]}
        with patch.object(module, 'should_pause_for_power', power_paused), \
                patch.object(module, 'codex_is_open', codex_open), \
                patch.object(module, 'UsageClient', client_factory), \
                patch.object(module.Widget, 'fetch_worker', request), \
                patch.object(module.Widget, 'save_settings'), \
                patch.object(module, 'load_settings', return_value=settings):
            root = tk.Tk()
            widget = module.Widget(root, SimpleNamespace(smoke=None, follow_codex=True))
            try:
                self.assertEqual(root.state(), 'withdrawn')
                codex_open.assert_not_called()
                client_factory.assert_not_called()
                self.assertEqual(len(root.tk.call('after', 'info')), 1)

                power_paused.return_value = False
                widget.check_availability()
                first_generation = widget.generation
                self.assertEqual(root.state(), 'normal')
                root.update_idletasks()
                self.assertEqual((root.winfo_x(), root.winfo_y()), position)
                self.assertTrue(request_started.wait(1))
                request.assert_called_once_with(first_client, first_generation)
                self.assertIsNotNone(widget.tick_timer)
                self.assertIsNotNone(widget.hover_poll_timer)

                power_paused.return_value = True
                codex_open.reset_mock()
                tick_timer, hover_timer = widget.tick_timer, widget.hover_poll_timer
                widget.check_availability()
                self.assertEqual(root.state(), 'withdrawn')
                first_client.shutdown.assert_called_once()
                self.assertNotIn(tick_timer, root.tk.call('after', 'info'))
                self.assertNotIn(hover_timer, root.tk.call('after', 'info'))
                codex_open.assert_not_called()
                widget.refresh()
                request.assert_called_once()

                widget.inbox.put((first_generation, 'ok', {'old': True}))
                power_paused.return_value = False
                codex_open.return_value = False
                widget.check_availability()
                self.assertEqual(root.state(), 'withdrawn')
                client_factory.assert_called_once()

                codex_open.return_value = True
                request_started.clear()
                widget.check_availability()
                self.assertEqual(root.state(), 'normal')
                self.assertTrue(request_started.wait(1))
                request.assert_called_with(resumed_client, widget.generation)
                widget.tick()
                self.assertIsNone(widget.data)
            finally:
                widget.close()
