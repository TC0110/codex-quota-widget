import ctypes
from ctypes import wintypes
from types import SimpleNamespace
import time
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from test_widget import load_widget_module
import taskbar_layout


class HoverTests(unittest.TestCase):
    def test_native_rectangle_bounds_and_occlusion(self):
        user = Mock()
        user.GetAncestor.side_effect = lambda hwnd, flag: hwnd
        user.IsWindowVisible.return_value = True
        point = [110, 210]

        def get_bounds(out):
            rect = ctypes.cast(out, ctypes.POINTER(wintypes.RECT)).contents
            rect.left, rect.top, rect.right, rect.bottom = 100, 200, 274, 240
            return 1

        def get_cursor(out):
            target = ctypes.cast(out, ctypes.POINTER(wintypes.POINT)).contents
            target.x, target.y = point
            return 1

        user.GetWindowRect.side_effect = lambda hwnd, out: get_bounds(out)
        user.GetCursorPos.side_effect = get_cursor
        # 10 is above the widget (20); 30 is the underlying taskbar.
        user.GetWindow.side_effect = lambda hwnd, flag: {20: 10, 10: 0}.get(hwnd, 0)
        with patch.object(taskbar_layout.ctypes, 'windll', SimpleNamespace(user32=user)):
            for hit, expected in ((20, True), (30, True), (10, False), (0, False)):
                user.WindowFromPoint.return_value = hit
                self.assertEqual(taskbar_layout.pointer_in_window(20), expected)
            user.WindowFromPoint.return_value = 30
            for x, y, expected in ((100, 200, True), (273, 239, True),
                                   (99, 200, False), (274, 210, False),
                                   (110, 199, False), (110, 240, False),
                                   (-100, 210, False)):
                point[:] = [x, y]
                self.assertEqual(taskbar_layout.pointer_in_window(20), expected)
            user.IsWindowVisible.return_value = False
            self.assertFalse(taskbar_layout.pointer_in_window(20))

    def test_transparent_padding_and_gap_keep_real_tooltip_open(self):
        module = load_widget_module()

        class FakeClient:
            def fetch(self):
                return {'rateLimits': {
                    'primary': {'usedPercent': 30, 'windowDurationMins': 300,
                                'resetsAt': time.time() + 3600},
                    'secondary': {'usedPercent': 20, 'windowDurationMins': 10080,
                                  'resetsAt': time.time() + 7200},
                }}

            def shutdown(self):
                pass

        root = tk.Tk()
        widget = None
        point = [0, 0]

        def get_cursor(out):
            target = ctypes.cast(out, ctypes.POINTER(wintypes.POINT)).contents
            target.x, target.y = point
            return 1

        with patch.object(module, 'should_pause_for_power', return_value=False), \
                patch.object(module, 'UsageClient', FakeClient), \
                patch.object(module, 'load_settings', return_value={
                    'placement': 'custom', 'x': 900, 'y': 100}), \
                patch.object(ctypes.windll.user32, 'GetCursorPos', side_effect=get_cursor):
            try:
                widget = module.Widget(root, SimpleNamespace(smoke=None, capture=None))
                widget.save_settings = lambda: None
                root.update()
                # This is transparent outer padding, with no icon or percentage.
                point[:] = [root.winfo_rootx() + 1, root.winfo_rooty() + 1]
                self.assertTrue(module.pointer_in_window(root.winfo_id()))
                widget.poll_hover()
                timer = widget.hover_timer
                self.assertIsNotNone(timer)
                widget.poll_hover()
                self.assertEqual(widget.hover_timer, timer)
                deadline = time.monotonic() + 3
                while widget.tooltip is None and time.monotonic() < deadline:
                    root.update()
                    time.sleep(.02)
                self.assertIsNotNone(widget.tooltip)
                tooltip = widget.tooltip
                details = tooltip.winfo_children()[0].cget('text')
                self.assertIn('5-hour: Resets in', details)
                self.assertIn('Weekly: Resets in', details)
                # Moving into the transparent inset between the rows keeps the tooltip.
                weekly = widget.row_views['Weekly']['frame']
                point[:] = [root.winfo_rootx() + 1, weekly.winfo_rooty()]
                widget.poll_hover()
                self.assertIs(widget.tooltip, tooltip)
                point[0] = root.winfo_rootx() - 1
                widget.poll_hover()
                self.assertIsNone(widget.tooltip)
                self.assertIsNone(widget.hover_timer)
                point[0] = root.winfo_rootx() + 1
                widget.poll_hover()
                self.assertIsNotNone(widget.hover_timer)
                point[0] = root.winfo_rootx() - 1
                widget.poll_hover()
                self.assertIsNone(widget.hover_timer)
                # Hidden, closed, dragging, or menu-open widgets cannot hover.
                point[0] = root.winfo_rootx() + 1
                widget.dragging = True
                self.assertFalse(widget.pointer_over_widget())
                widget.dragging = False
                with patch.object(widget.menu, 'winfo_ismapped', return_value=True):
                    self.assertFalse(widget.pointer_over_widget())
                widget.app_open = False
                self.assertFalse(widget.pointer_over_widget())
                widget.app_open = True
                root.withdraw()
                self.assertFalse(widget.pointer_over_widget())
                widget.closing = True
                with patch.object(root, 'after') as after:
                    widget.poll_hover()
                    after.assert_not_called()
                widget.closing = False
            finally:
                if widget:
                    widget.close()
                else:
                    root.destroy()


if __name__ == '__main__':
    unittest.main()
