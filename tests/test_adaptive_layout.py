import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_widget import load_widget_module


def limits(plan, primary=None, secondary=None):
    def window(minutes):
        return None if minutes is None else {'windowDurationMins': minutes, 'usedPercent': 23}
    return {'rateLimitsByLimitId': {'codex': {
        'planType': plan, 'primary': window(primary), 'secondary': window(secondary)}}}


class AdaptiveLayoutTests(unittest.TestCase):
    def test_plan_changes_reflow_persistent_controls_and_preserve_stale_layout(self):
        module = load_widget_module()

        class FakeClient:
            def fetch(self):
                return limits('plus', 300, 10080)

            def shutdown(self):
                pass

        with patch.object(module, 'should_pause_for_power', return_value=False), \
                patch.object(module, 'UsageClient', FakeClient), patch.object(
                module, 'load_settings', return_value={'placement': 'custom', 'x': 100, 'y': 100}):
            root = tk.Tk()
            widget = module.Widget(root, SimpleNamespace(smoke=None, capture=None))
            widget.save_settings = lambda: None
            try:
                deadline = time.monotonic() + 3
                while widget.updated is None and time.monotonic() < deadline:
                    root.update()
                    time.sleep(.01)
                self.assertIsNotNone(widget.updated)
                views = dict(widget.row_views)
                left = views['5-hour']['frame'].winfo_rootx()
                full_width = root.winfo_width()
                full_height = root.winfo_height()
                row_height = views['5-hour']['frame'].winfo_height()
                self.assertLess(full_width, widget.px(85))
                self.assertEqual(full_height, 2 * row_height + 2 * widget.px(1))
                self.assertEqual(widget.percent_font.cget('size'), 10)
                self.assertEqual(widget.percent_font.cget('family'), 'Segoe UI Semibold')
                self.assertLess(widget.unit_font.cget('size'), widget.percent_font.cget('size'))
                unit_left = views['5-hour']['unit'].winfo_rootx()
                mixed = limits('plus', 300, 10080)
                bucket = mixed['rateLimitsByLimitId']['codex']
                bucket['primary']['usedPercent'] = 100
                bucket['secondary']['usedPercent'] = 22
                widget.inbox.put((widget.generation, 'ok', mixed))
                widget.tick()
                root.update()
                clock_value = views['5-hour']['percent']
                weekly_value = views['Weekly']['percent']
                self.assertEqual((clock_value.cget('text'), weekly_value.cget('text')), ('0', '78'))
                self.assertGreater(clock_value.winfo_rootx(), weekly_value.winfo_rootx())
                self.assertEqual(clock_value.winfo_rootx() + clock_value.winfo_width(),
                                 weekly_value.winfo_rootx() + weekly_value.winfo_width())
                self.assertEqual(root.winfo_width(), full_width)
                events = []
                root.bind('<Unmap>', lambda e: events.append(e.widget) if e.widget is root else None)
                root.bind('<Destroy>', lambda e: events.append(e.widget))

                for plan, primary, secondary, labels in (
                    ('prolite', 10080, None, ['Weekly']),
                    ('pro', None, 10080, ['Weekly']),
                    ('future-plan', 10080, None, ['Weekly']),
                    ('pro', 300, 10080, ['5-hour', 'Weekly']),
                    ('plus', 300, 10080, ['5-hour', 'Weekly']),
                    ('plus', 300, None, ['5-hour']),
                    ('prolite', 10080, None, ['Weekly']),
                ):
                    widget.inbox.put((widget.generation, 'ok', limits(plan, primary, secondary)))
                    widget.tick()
                    root.update()  # Deliver the native window resize before measuring children.
                    self.assertEqual([row['label'] for row, _ in widget.rows], labels)
                    self.assertEqual(root.winfo_width(), full_width)
                    self.assertEqual(root.winfo_height(), len(labels) * row_height + 2 * widget.px(1))
                    for index, label in enumerate(labels):
                        view = widget.row_views[label]
                        self.assertIs(view, views[label])
                        self.assertTrue(view['frame'].winfo_ismapped())
                        self.assertEqual(int(view['frame'].grid_info()['row']), index)
                        self.assertEqual(view['icon'].winfo_rootx(), left)
                        self.assertEqual(view['unit'].winfo_rootx(), unit_left)
                        self.assertEqual(view['frame'].winfo_rooty(),
                                         root.winfo_rooty() + widget.px(1) + index * row_height)
                        self.assertEqual(view['percent'].cget('text') + view['unit'].cget('text'), '77%')
                    first = widget.row_views[labels[0]]['frame']
                    self.assertEqual(first.winfo_rootx(), left)
                    for label in set(views) - set(labels):
                        self.assertFalse(views[label]['frame'].winfo_ismapped())

                geometry = root.geometry()
                widest = limits('prolite', 10080)
                widest['rateLimitsByLimitId']['codex']['primary']['usedPercent'] = 0
                widget.inbox.put((widget.generation, 'ok', widest))
                widget.tick()
                widget.inbox.put((widget.generation, 'error', 'Offline'))
                widget.tick()
                root.update_idletasks()
                self.assertEqual([row['label'] for row, _ in widget.rows], ['Weekly'])
                self.assertEqual(root.geometry(), geometry)
                percent = widget.rows[0][1]
                unit = views['Weekly']['unit']
                self.assertEqual(percent.cget('text') + unit.cget('text'), '100%*')
                self.assertEqual(unit.winfo_rootx(), unit_left)
                self.assertLessEqual(unit.winfo_rootx() + unit.winfo_reqwidth(),
                                     root.winfo_rootx() + root.winfo_width())
                self.assertEqual(events, [])
            finally:
                widget.close()
