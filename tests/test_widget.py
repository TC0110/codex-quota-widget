import importlib.machinery
import importlib.util
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch
import queue
from types import SimpleNamespace

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
from usage_client import UsageClient, UsageError, usage_rows, reset_label


def load_widget_module():
    loader = importlib.machinery.SourceFileLoader('widget', str(APP / 'widget.pyw'))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module

class Tests(unittest.TestCase):
    def test_placement_recovers_independently_of_usage_and_lost_mouse_release(self):
        module = load_widget_module()
        widget = module.Widget.__new__(module.Widget)
        widget.root = Mock()
        widget.app_open, widget.closing = True, False
        widget.placement, widget.dragging = 'taskbar', True
        widget.fit_window = Mock(side_effect=[module.tk.TclError(), None])
        widget.update_usage = Mock(side_effect=module.tk.TclError())
        with self.assertRaises(module.tk.TclError):
            widget.tick()
        self.assertEqual(widget.root.after.call_args.args[1], widget.tick)
        user = Mock()
        user.GetAsyncKeyState.side_effect = [0x8000, 0]
        with patch.object(module.ctypes, 'windll', SimpleNamespace(user32=user)):
            widget.check_placement()
            widget.fit_window.assert_not_called()
            with self.assertRaises(module.tk.TclError):
                widget.check_placement()
            self.assertFalse(widget.dragging)
            widget.root.after.assert_called_with(500, widget.check_placement)
            widget.check_placement()
            widget.placement = 'custom'
            widget.check_placement()
            self.assertEqual(widget.fit_window.call_count, 2)

    def client(self, mode):
        return UsageClient([sys.executable, '-u', str(Path(__file__).with_name('fake_server.py')), mode], timeout=.6)

    def test_remaining_clamp_and_missing(self):
        data = {'rateLimitsByLimitId': {'codex': {'primary': {'usedPercent': 78, 'windowDurationMins': 300},
                                                   'secondary': {'usedPercent': 60, 'windowDurationMins': 10080}}}}
        rows = usage_rows(data)
        self.assertEqual([(r['label'], r['remaining']) for r in rows], [('5-hour', 22), ('Weekly', 40)])
        for used, expected in [(None, None), (True, None), (float('nan'), None), (110, 0), (-10, 100)]:
            self.assertEqual(usage_rows({'rateLimits': {'primary': {'usedPercent': used}}})[0]['remaining'], expected)
        self.assertEqual(usage_rows({}), [])

    def test_multiple_buckets_and_authoritative_map(self):
        rows = usage_rows({'rateLimits': {'primary': {'usedPercent': 99}}, 'rateLimitsByLimitId': {
            'model': {'primary': {'usedPercent': 12}}, 'codex': {'primary': None}}})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['bucket'], 'model')
        self.assertEqual(rows[0]['remaining'], 88)

    def test_reset_does_not_infer_recovery(self):
        self.assertIn('awaiting update', reset_label(100, now=101))
        self.assertEqual(reset_label(None), 'Reset time unavailable')
        self.assertEqual(reset_label(172900, now=100), 'Resets in 2d 0h')

    def test_real_stdio_transport_reuses_process(self):
        c = self.client('ok')
        try:
            self.assertEqual(usage_rows(c.fetch())[0]['remaining'], 22)
            pid = c.process.pid
            self.assertEqual(usage_rows(c.fetch())[0]['remaining'], 22)
            self.assertEqual(c.process.pid, pid)
        finally: c.shutdown()
        self.assertIsNone(c.process)

    def test_auth_does_not_leak_server_message(self):
        c = self.client('auth')
        try:
            with self.assertRaises(UsageError) as caught: c.fetch()
            self.assertNotIn('SECRET', str(caught.exception))
            self.assertIn('Sign in', str(caught.exception))
        finally: c.shutdown()

    def test_timeout_and_server_exit_are_bounded(self):
        for mode in ('timeout', 'eof'):
            c = self.client(mode)
            started = time.monotonic()
            with self.assertRaises(UsageError): c.fetch()
            self.assertLess(time.monotonic() - started, 5)
            self.assertIsNone(c.process)

    def test_shutdown_during_request_and_no_restart(self):
        c = self.client('timeout')
        errors = []
        def fetch():
            try: c.fetch()
            except UsageError: errors.append(True)
        t = threading.Thread(target=fetch)
        t.start()
        time.sleep(.1)
        process = c.process
        c.shutdown()
        t.join(4)
        self.assertFalse(t.is_alive())
        self.assertTrue(errors)
        if process: self.assertIsNotNone(process.poll())
        with self.assertRaises(UsageError): c.fetch()
        self.assertIsNone(c.process)

    def test_quota_color_thresholds(self):
        module = load_widget_module()
        for remaining, expected in ((51, module.GREEN), (50, module.AMBER),
                                    (26, module.AMBER), (25, module.RED), (0, module.RED),
                                    (None, module.MUTED)):
            with self.subTest(remaining=remaining):
                self.assertEqual(module.quota_color(remaining, False), expected)
                self.assertEqual(module.quota_color(remaining, True), module.MUTED)

    def test_ui_keeps_stale_values_and_refreshes_on_schedule(self):
        # Test the real scheduler/UI against a deterministic client, without network.
        module = load_widget_module()
        import tkinter as tk
        class FakeClient:
            calls = 0
            def fetch(self):
                self.calls += 1
                if self.calls > 1: raise UsageError('Offline. Retrying automatically.')
                return {'rateLimits': {'primary': {'usedPercent': 78, 'windowDurationMins': 300}}}
            def shutdown(self): pass
        module.UsageClient = FakeClient
        module.should_pause_for_power = lambda: False
        module.load_settings = lambda: {'x': 900, 'y': 100, 'topmost': True}
        class Args:
            smoke = None
            capture = None
        root = tk.Tk()
        area = module.Widget.work_area()
        taskbar = {'rect': (area[0], area[3], area[2], area[3] + 200),
                   'visible_rect': (area[0], area[3], area[2], area[3] + 200),
                   'handle': 123, 'visible': True, 'fullscreen': False}
        module.taskbar_state = lambda: taskbar
        raises = []
        module.restore_widget_above_taskbar = lambda taskbar_hwnd, widget_hwnd: raises.append(
            (taskbar_hwnd, widget_hwnd))
        try:
            widget = module.Widget(root, Args())
            root.withdraw()
            widget.save_settings = lambda: None
            def pump_until(predicate):
                deadline = time.monotonic() + 3
                while not predicate() and time.monotonic() < deadline:
                    root.update()
                    time.sleep(.03)
                self.assertTrue(predicate())
            pump_until(lambda: widget.updated is not None)
            self.assertEqual(widget.next_refresh % 60, 0)
            self.assertEqual(widget.rows[0][0]['remaining'], 22)
            # Refresh success updates existing controls/items without an empty frame.
            views_before = tuple(widget.content.winfo_children())
            percent_before = widget.rows[0][1]
            icon_before = widget.row_views['5-hour']['icon']
            icon_glyph = icon_before.cget('text')
            geometry_before = root.geometry()
            events = []
            root.bind('<Unmap>', lambda e: events.append('unmap'), add='+')
            root.bind('<Map>', lambda e: events.append('map'), add='+')
            root.bind('<Destroy>', lambda e: events.append('destroy'), add='+')
            for used, expected, color in ((95, '5%', module.RED), (40, '60%', module.GREEN),
                                          (None, '—', module.MUTED), (78, '22%', module.RED)):
                widget.inbox.put((widget.generation, 'ok', {'rateLimits': {
                    'primary': {'usedPercent': used, 'windowDurationMins': 300}}}))
                widget.tick()
                root.update_idletasks()
                self.assertEqual(tuple(widget.content.winfo_children()), views_before)
                self.assertIs(widget.rows[0][1], percent_before)
                self.assertIs(widget.row_views['5-hour']['icon'], icon_before)
                self.assertEqual(icon_before.cget('text'), icon_glyph)
                unit = widget.row_views['5-hour']['unit']
                self.assertEqual(percent_before.cget('text') + unit.cget('text'), expected)
                self.assertEqual(percent_before.cget('fg'), color)
                self.assertEqual(root.geometry(), geometry_before)
            self.assertEqual(events, [])
            root.unbind('<Unmap>')
            root.unbind('<Map>')
            root.unbind('<Destroy>')
            widget.next_refresh = 0
            pump_until(lambda: widget.error is not None)
            self.assertIn('STALE', widget.status_text)
            self.assertIn('*', widget.row_views['5-hour']['unit'].cget('text'))
            self.assertEqual(widget.rows[0][0]['remaining'], 22)
            self.assertEqual(widget.client.calls, 2)
            self.assertTrue(root.attributes('-topmost'))
            self.assertEqual(root.attributes('-transparentcolor'), module.BG)
            self.assertEqual(widget.placement, 'taskbar')
            self.assertEqual(root.winfo_x(), area[0] + widget.px(12))
            self.assertGreaterEqual(root.winfo_y(), area[3])
            raises.clear()
            widget.fit_window()
            self.assertEqual(len(raises), 1)
            self.assertEqual(raises[0][0], taskbar['handle'])
            for label, glyph in (('5-hour', '\ue823'), ('Weekly', '\ue787')):
                view = widget.row_views[label]
                self.assertEqual(view['icon'].cget('text'), glyph)
                self.assertEqual(view['icon'].cget('fg'), module.ICON_FG)
            # A fullscreen app or a hidden taskbar must suppress the docked overlay.
            taskbar['fullscreen'] = True
            raises.clear()
            widget.fit_window()
            self.assertEqual(root.state(), 'withdrawn')
            self.assertEqual(raises, [])
            taskbar['fullscreen'] = False
            widget.fit_window()
            self.assertNotEqual(root.state(), 'withdrawn')
            self.assertEqual(len(raises), 1)
            taskbar['visible'] = False
            raises.clear()
            widget.fit_window()
            self.assertEqual(root.state(), 'withdrawn')
            self.assertEqual(raises, [])
            taskbar['visible'] = True
            widget.topmost.set(False)
            widget.fit_window()
            self.assertEqual(raises, [])
            widget.topmost.set(True)
            widget.fit_window()
            root.deiconify()
            root.update()
            widget.drag_origin = (0, 0)
            class Event:
                x_root, y_root = -10, 20
            widget.drag(Event())
            root.update_idletasks()
            self.assertEqual(root.winfo_x(), -10)
            widget.dragging = True
            widget.end_drag(Event())
            self.assertEqual(widget.placement, 'custom')
            area = widget.work_area()
            root.geometry(f'+{area[2] - 320}+{area[3] - 30}')
            root.update_idletasks()
            widget.fit_window()
            root.update_idletasks()
            self.assertLessEqual(root.winfo_y() + root.winfo_height(), area[3])
            # Closing Codex hides the window, stops polling, and invalidates old replies.
            old_generation = widget.generation
            widget.set_app_open(False)
            self.assertEqual(root.state(), 'withdrawn')
            widget.next_refresh = 0
            widget.tick()
            self.assertEqual(widget.client.calls, 2)
            widget.inbox.put((old_generation, 'ok', {'rateLimits': {'primary': {'usedPercent': 99}}}))
            widget.tick()
            self.assertEqual(widget.rows[0][0]['remaining'], 22)
            # Reopening creates a fresh client and immediately fetches fresh data.
            widget.set_app_open(True)
            pump_until(lambda: widget.updated is not None and not widget.busy)
            self.assertEqual(widget.client.calls, 1)
            self.assertEqual(widget.rows[0][0]['remaining'], 22)
            self.assertNotEqual(root.state(), 'withdrawn')
            self.assertEqual(len(widget.content.winfo_children()), 2)
            self.assertLess(root.winfo_height(), 180)
            widget.reset_position()
            root.update_idletasks()
            self.assertEqual(widget.placement, 'taskbar')
            self.assertEqual(root.winfo_x(), area[0] + widget.px(12))
        finally:
            widget.close()

    def test_codex_image_detection_excludes_cli_and_other_chatgpt(self):
        from codex_watch import is_codex_desktop_image
        self.assertTrue(is_codex_desktop_image(r'C:\Program Files\WindowsApps\OpenAI.Codex_26.1013_x64__abc\app\ChatGPT.exe'))
        self.assertTrue(is_codex_desktop_image(r'C:\Program Files\WindowsApps\OpenAI.Codex_27.1_x64__abc\app\Codex.exe'))
        self.assertFalse(is_codex_desktop_image(r'C:\Users\ExampleUser\AppData\Local\OpenAI\Codex\bin\hash\codex.exe'))
        self.assertFalse(is_codex_desktop_image(r'C:\Program Files\WindowsApps\OpenAI.ChatGPT_1.0\app\ChatGPT.exe'))
        self.assertFalse(is_codex_desktop_image(r'C:\Python311\pythonw.exe'))

    def test_taskbar_anchor_and_fullscreen_bounds(self):
        from taskbar_layout import anchor_position, covers_monitor, is_fullscreen_app, taskbar_precedes_window
        self.assertEqual(anchor_position((0, 2040, 3840, 2160), 435, 90, 30), (30, 2055))
        self.assertEqual(anchor_position((-1920, 1040, 0, 1080), 174, 36, 12), (-1908, 1042))
        self.assertTrue(covers_monitor((0, 0, 3840, 2160), (0, 0, 3840, 2160)))
        self.assertFalse(covers_monitor((0, 0, 3840, 2040), (0, 0, 3840, 2160)))
        for shell_class in ('Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd'):
            self.assertFalse(is_fullscreen_app((0, 0, 3840, 2160), (0, 0, 3840, 2160), shell_class))
        self.assertTrue(is_fullscreen_app((0, 0, 3840, 2160), (0, 0, 3840, 2160), 'Chrome_WidgetWin_1'))
        z_order = {20: 10, 10: 5, 5: 0}
        self.assertTrue(taskbar_precedes_window(10, 20, z_order.get))
        self.assertFalse(taskbar_precedes_window(8, 20, z_order.get))
        self.assertFalse(taskbar_precedes_window(5, 20, z_order.get, limit=1))

    def test_next_refresh_is_a_clock_minute_boundary(self):
        from refresh_timing import next_minute_boundary
        for now, expected in ((0, 60), (23.25, 60), (59.999, 60), (60, 120),
                              (3599.999, 3600), (3600, 3660), (86400.1, 86460)):
            self.assertEqual(next_minute_boundary(now), expected)

    def test_ui_checks_align_with_clock_half_seconds(self):
        from refresh_timing import ui_tick_delay_ms
        for now, expected in ((0, 500), (0.25, 250), (0.5, 500), (59.75, 250), (59.999, 1)):
            self.assertAlmostEqual(ui_tick_delay_ms(now), expected, delta=1)
            self.assertGreaterEqual(ui_tick_delay_ms(now), 1)
            self.assertLessEqual(ui_tick_delay_ms(now), 500)

    def test_clock_schedule_skips_duplicates_and_recovers_from_clock_changes(self):
        module = load_widget_module()
        widget = module.Widget.__new__(module.Widget)
        widget.closing = False
        widget.inbox = queue.Queue()
        widget.app_open, widget.busy = True, False
        widget.placement, widget.dragging = 'custom', False
        widget.next_refresh, widget.last_clock_time = 180, 120
        widget.update_status = Mock()
        widget.refresh = Mock()
        widget.root = SimpleNamespace(after=Mock())
        with patch.object(module.time, 'time') as clock:
            clock.return_value = 179.99
            widget.tick()
            widget.refresh.assert_not_called()
            clock.return_value = 180.0
            widget.tick()
            self.assertEqual(widget.refresh.call_count, 1)
            self.assertEqual(widget.next_refresh, 240)
            clock.return_value = 180.2
            widget.tick()
            self.assertEqual(widget.refresh.call_count, 1)
            # A busy request skips a boundary rather than starting late/overlapping.
            widget.busy = True
            clock.return_value = 240.0
            widget.tick()
            widget.busy = False
            clock.return_value = 240.2
            widget.tick()
            self.assertEqual(widget.refresh.call_count, 1)
            self.assertEqual(widget.next_refresh, 300)
            # Waking several minutes later produces just one request.
            clock.return_value = 1000.0
            widget.tick()
            self.assertEqual(widget.refresh.call_count, 2)
            self.assertEqual(widget.next_refresh, 1020)
            widget.tick()
            self.assertEqual(widget.refresh.call_count, 2)
            # A backward clock adjustment rebases to the new next minute.
            clock.return_value = 100.0
            widget.tick()
            self.assertEqual(widget.next_refresh, 120)
            self.assertEqual(widget.refresh.call_count, 2)
            clock.return_value = 120.0
            widget.app_open = False
            widget.tick()
            self.assertEqual(widget.refresh.call_count, 2)
            self.assertEqual(widget.next_refresh, 120)

if __name__ == '__main__': unittest.main(verbosity=2)
