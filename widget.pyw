"""Small native Windows/Tk usage widget. Python standard library only."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import font as tkfont
import webbrowser

from usage_client import UsageClient, UsageError, usage_rows, reset_label
from codex_watch import codex_is_open
from power_status import should_pause_for_power
from taskbar_layout import taskbar_state, anchor_position, restore_widget_above_taskbar, pointer_in_window
from refresh_timing import next_minute_boundary, ui_tick_delay_ms

HERE = Path(__file__).resolve().parent
BG = '#010203'  # Windows color key: background is transparent, foreground stays opaque.
FG = '#ffffff'
MUTED = '#9da3b0'
ICON_SIZE = 14
ICON_GAP = 4
ICON_FG = '#c4ccd0'
QUOTA_ICONS = {'5-hour': '\ue823', 'Weekly': '\ue787'}  # Recent (clock), Calendar
HORIZONTAL_INSET = 2
GREEN = '#a0dfc5'
AMBER = '#f2c078'
RED = '#ff8e92'


ORANGE_AT = 50
RED_AT = 25


def quota_color(remaining, stale):
    if stale or remaining is None:
        return MUTED
    if remaining <= RED_AT:
        return RED
    return AMBER if remaining <= ORANGE_AT else GREEN


def load_settings():
    try:
        data = json.loads((HERE / 'settings.json').read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class Widget:
    def __init__(self, root, args):
        self.root, self.args = root, args
        self.client = None
        self.inbox = queue.Queue()
        self.data = None
        self.updated = None
        self.error = None
        self.busy = False
        self.closing = False
        self.rows = []
        self.row_views = {}
        self.next_refresh = 0
        self.last_clock_time = time.time()
        self.generation = 0
        self.follow_codex = getattr(args, 'follow_codex', False)
        self.app_open = False
        self.tick_timer = None
        self.placement_timer = None
        self.hover_poll_timer = None
        self.tooltip = None
        self.hover_timer = None
        self.settings = load_settings()
        self.placement = 'custom' if self.settings.get('placement') == 'custom' else 'taskbar'
        self.dragging = False
        self.drag_moved = False
        available_fonts = set(tkfont.families(root))
        self.font_family = 'Segoe UI Variable Small' if 'Segoe UI Variable Small' in available_fonts else 'Segoe UI'
        # Match the pixel geometry to Tk's Windows DPI scaling for point-sized fonts.
        self.scale = root.winfo_fpixels('1i') / 96
        self.percent_font = tkfont.Font(root=root, family='Segoe UI Semibold', size=10)
        self.unit_font = tkfont.Font(root=root, family=self.font_family, size=8)
        icon_family = 'Segoe Fluent Icons' if 'Segoe Fluent Icons' in available_fonts else 'Segoe MDL2 Assets'
        self.icon_font = tkfont.Font(root=root, family=icon_family, size=-self.px(ICON_SIZE))
        self.number_width = max(self.percent_font.measure(str(value)) for value in range(101))
        self.unit_width = self.unit_font.measure('%*')
        self.topmost = tk.BooleanVar(value=self.settings.get('topmost', True) is not False)
        self.root.withdraw()
        self.root.title('Codex Usage')
        self.root.configure(bg=BG)
        self.root.overrideredirect(True)
        self.root.attributes('-transparentcolor', BG)
        self.root.attributes('-topmost', self.topmost.get())
        self.root.resizable(False, False)
        self.root.protocol('WM_DELETE_WINDOW', self.close)
        self.root.bind('<Escape>', lambda e: self.close())
        self.root.bind('<F5>', lambda e: self.refresh())
        self.root.bind('<Button-3>', self.show_menu)
        outer = tk.Frame(root, bg=BG, highlightthickness=0, borderwidth=0)
        outer.pack(fill='both', expand=True)
        self.content = tk.Frame(outer, bg=BG)
        self.content.pack(fill='both', expand=True, padx=self.px(HORIZONTAL_INSET), pady=self.px(1))
        self.root.bind('<ButtonPress-1>', self.start_drag)
        self.root.bind('<B1-Motion>', self.drag)
        self.root.bind('<ButtonRelease-1>', self.end_drag)
        self.menu = tk.Menu(root, tearoff=False)
        self.menu.add_command(label='Connecting…', state='disabled')
        self.menu.add_separator()
        self.menu.add_command(label='Refresh now (F5)', command=self.refresh)
        self.menu.add_command(label='Open usage dashboard', command=lambda: webbrowser.open('https://chatgpt.com/codex/settings/usage'))
        self.menu.add_checkbutton(label='Always on top', variable=self.topmost, command=self.toggle_topmost)
        self.menu.add_command(label='Reset to taskbar (bottom left)', command=self.reset_position)
        self.menu.add_separator()
        self.menu.add_command(label='Quit widget and watcher (Esc)', command=self.close)
        self.root.update_idletasks()
        width = self.px(ICON_SIZE) + self.px(ICON_GAP) + 2 * self.px(HORIZONTAL_INSET) + self.number_width + self.px(1) + self.unit_width
        area = self.work_area()
        x = self.settings.get('x', area[2] - width - 20)
        y = self.settings.get('y', area[1] + 24)
        if not isinstance(x, int): x = area[2] - width - 20
        if not isinstance(y, int): y = area[1] + 24
        area = self.work_area(x + width // 2, y)
        self.initial_position = (max(area[0], min(x, area[2] - width)),
                                 max(area[1], min(y, area[3] - self.px(65))))
        self.check_availability()
        if args.smoke:
            self.root.after(35000, self.smoke_finish)

    def px(self, value):
        return max(1, round(value * self.scale))

    def check_placement(self):
        # Keep Explorer recovery independent of network and status callbacks.
        if self.closing:
            return
        try:
            if not self.app_open or self.placement != 'taskbar':
                return
            if self.dragging:
                # Windows can lose the release event when mouse capture changes.
                user = ctypes.windll.user32
                primary = 2 if user.GetSystemMetrics(23) else 1  # SM_SWAPBUTTON
                if user.GetAsyncKeyState(primary) & 0x8000:
                    return
                self.dragging = False
            self.fit_window()
        finally:
            if self.app_open and not self.closing:
                self.placement_timer = self.root.after(500, self.check_placement)

    def check_availability(self):
        if self.closing:
            return
        can_run = not should_pause_for_power() and (not self.follow_codex or codex_is_open())
        self.set_app_open(can_run)
        self.root.after(2000, self.check_availability)

    def set_app_open(self, is_open):
        if is_open == self.app_open:
            return
        self.app_open = is_open
        self.generation += 1
        self.busy = False
        if is_open:
            self.client = UsageClient()
            self.data, self.updated, self.error = None, None, None
            self.render_rows()
            self.fit_window()
            self.root.attributes('-topmost', self.topmost.get())
            self.refresh()
            self.tick_timer = self.root.after(150, self.tick)
            self.placement_timer = self.root.after(500, self.check_placement)
            self.hover_poll_timer = self.root.after(100, self.poll_hover)
        else:
            self.save_settings()
            for timer in (self.tick_timer, self.hover_poll_timer, self.placement_timer):
                if timer is not None:
                    self.root.after_cancel(timer)
            self.tick_timer = self.hover_poll_timer = self.placement_timer = None
            self.hide_tooltip()
            self.menu.unpost()
            self.root.withdraw()
            self.dragging = False
            self.client.shutdown()

    def pointer_over_widget(self):
        return (self.app_open and not self.closing and not self.dragging
                and self.root.state() == 'normal' and not self.menu.winfo_ismapped()
                and pointer_in_window(self.root.winfo_id()))

    def poll_hover(self):
        if self.closing or not self.app_open:
            return
        # Color-key gaps never receive Tk mouse events. Track the whole native
        # window rectangle instead, without changing its transparent appearance.
        if self.pointer_over_widget():
            if self.hover_timer is None and self.tooltip is None:
                self.hover_timer = self.root.after(650, self.show_tooltip)
        else:
            self.hide_tooltip()
        self.hover_poll_timer = self.root.after(100, self.poll_hover)

    def hide_tooltip(self):
        if self.hover_timer:
            self.root.after_cancel(self.hover_timer)
            self.hover_timer = None
        if self.tooltip:
            self.tooltip.destroy()
            self.tooltip = None

    def show_tooltip(self):
        self.hover_timer = None
        if not self.pointer_over_widget() or self.busy and self.updated is None:
            return
        details = [f"{row['label']}: {reset_label(row.get('reset'))}" for row, _ in self.rows]
        if self.error:
            details.append(self.error)
        self.tooltip = tk.Toplevel(self.root)
        self.tooltip.overrideredirect(True)
        self.tooltip.attributes('-topmost', True)
        tk.Label(self.tooltip, text='\n'.join(details), bg='#272b33', fg=FG,
                 font=(self.font_family, 8), padx=8, pady=5, justify='left').pack()
        self.tooltip.update_idletasks()
        x, y = self.root.winfo_x(), self.root.winfo_y()
        left, top, right, bottom = self.work_area(x, y)
        x = max(left, min(x, right - self.tooltip.winfo_reqwidth()))
        y = max(top, min(y - self.tooltip.winfo_reqheight() - self.px(4), bottom - self.tooltip.winfo_reqheight()))
        self.tooltip.geometry(f'+{x}+{y}')

    @staticmethod
    def work_area(x=None, y=None):
        if x is not None and y is not None:
            class MonitorInfo(ctypes.Structure):
                _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT),
                            ('work', wintypes.RECT), ('flags', wintypes.DWORD)]
            user32 = ctypes.windll.user32
            user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
            user32.MonitorFromPoint.restype = wintypes.HANDLE
            user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
            info = MonitorInfo()
            info.size = ctypes.sizeof(info)
            monitor = user32.MonitorFromPoint(wintypes.POINT(x, y), 2)
            if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                return info.work.left, info.work.top, info.work.right, info.work.bottom
        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0):
            return rect.left, rect.top, rect.right, rect.bottom
        return 0, 0, 1920, 1080

    def fit_window(self):
        if self.dragging:
            return
        self.root.update_idletasks()
        width = self.root.winfo_reqwidth()
        height = self.root.winfo_reqheight()
        # A window that has never been mapped does not yet report its position.
        x, y = self.initial_position or (self.root.winfo_x(), self.root.winfo_y())
        self.initial_position = None
        if self.placement == 'taskbar' and not self.dragging:
            state = taskbar_state()
            if state and state['rect'][2] - state['rect'][0] > state['rect'][3] - state['rect'][1]:
                x, y = anchor_position(state['rect'], width, height, self.px(12))
                visible = state['visible_rect']
                can_show = (state['visible'] and not state['fullscreen']
                            and visible[3] - visible[1] >= height)
                if self.app_open and can_show:
                    if self.root.state() == 'withdrawn':
                        self.root.deiconify()
                elif self.app_open:
                    self.hide_tooltip()
                    self.root.withdraw()
                self.root.geometry(f'{width}x{height}+{x}+{y}')
                if self.app_open and can_show and self.topmost.get():
                    restore_widget_above_taskbar(state['handle'], self.root.winfo_id())
                return
            # Explorer not ready or a vertical taskbar: stay inside the work area.
            left, top, right, bottom = self.work_area()
            x, y = left + self.px(12), bottom - height - self.px(4)
        left, top, right, bottom = self.work_area(x + width // 2, y)
        x = max(left, min(x, right - width))
        y = max(top, min(y, bottom - height))
        self.root.geometry(f'{width}x{height}+{x}+{y}')
        if self.app_open and self.root.state() == 'withdrawn':
            self.root.deiconify()

    def start_drag(self, event):
        self.hide_tooltip()
        self.dragging = True
        self.drag_moved = False
        self.drag_origin = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def drag(self, event):
        x, y = event.x_root - self.drag_origin[0], event.y_root - self.drag_origin[1]
        self.drag_moved = self.drag_moved or abs(x - self.root.winfo_x()) > 2 or abs(y - self.root.winfo_y()) > 2
        self.root.geometry(f'+{x}+{y}')

    def end_drag(self, event):
        if self.dragging:
            self.dragging = False
            if self.drag_moved:
                self.placement = 'custom'
            self.fit_window()
            self.save_settings()

    def reset_position(self):
        self.dragging = False
        self.placement = 'taskbar'
        self.fit_window()
        self.save_settings()

    def show_menu(self, event):
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def toggle_topmost(self):
        self.root.attributes('-topmost', self.topmost.get())
        self.save_settings()

    def save_settings(self):
        if self.args.smoke or self.initial_position is not None:
            return
        try:
            path = HERE / 'settings.json'
            tmp = path.with_suffix('.tmp')
            tmp.write_text(json.dumps({'x': self.root.winfo_x(), 'y': self.root.winfo_y(),
                                       'topmost': self.topmost.get(), 'placement': self.placement}, indent=2), encoding='utf-8')
            tmp.replace(path)
        except OSError:
            pass

    def refresh(self):
        if self.busy or self.closing or not self.app_open:
            return
        self.busy = True
        self.next_refresh = next_minute_boundary(time.time())
        self.update_status()
        if self.app_open and self.placement == 'taskbar' and not self.dragging:
            self.fit_window()
        threading.Thread(target=self.fetch_worker, args=(self.client, self.generation), daemon=True).start()

    def fetch_worker(self, client, generation):
        try:
            result = client.fetch()
            self.inbox.put((generation, 'ok', result))
        except UsageError as exc:
            self.inbox.put((generation, 'error', str(exc)))

    def tick(self):
        if self.closing or not self.app_open:
            return
        try:
            self.update_usage()
        finally:
            if self.app_open and not self.closing:
                self.tick_timer = self.root.after(ui_tick_delay_ms(time.time()), self.tick)

    def update_usage(self):
        while True:
            try: generation, kind, value = self.inbox.get_nowait()
            except queue.Empty: break
            if generation != self.generation:
                continue
            self.busy = False
            if kind == 'ok':
                self.data, self.updated, self.error = value, time.time(), None
                self.render_rows()
            else:
                self.error = value
            if self.args.smoke:
                self.root.after(500, self.smoke_finish)
        self.update_status()
        now = time.time()
        if now < self.last_clock_time:
            self.next_refresh = next_minute_boundary(now)
        self.last_clock_time = now
        if now >= self.next_refresh:
            # Consume this boundary even if a request is busy.
            # After sleep/a clock jump, issue at most one read rather than catch up.
            self.next_refresh = next_minute_boundary(now)
            if self.app_open and not self.busy:
                self.refresh()

    def render_rows(self):
        previous_labels = tuple(row['label'] for row, _ in self.rows)
        self.rows = []
        data = self.data or {}
        buckets = data.get('rateLimitsByLimitId')
        bucket = buckets.get('codex', {}) if isinstance(buckets, dict) and buckets else data.get('rateLimits', {})
        reported = usage_rows({'rateLimits': bucket})
        # Use the actual windows, not a plan-name assumption: Pro variants and
        # future subscriptions may report different combinations of limits.
        labels = tuple(label for label in ('5-hour', 'Weekly')
                       if any(row['label'] == label for row in reported))
        # Before usable data arrives, retain explicit unknown placeholders.
        labels = labels or ('5-hour', 'Weekly')
        layout_changed = labels != previous_labels
        if layout_changed:
            self.hide_tooltip()
            for label, view in self.row_views.items():
                if label not in labels:
                    view['frame'].grid_remove()
        for index, label in enumerate(labels):
            row = next((r for r in reported if r['label'] == label),
                       {'label': label, 'remaining': None, 'reset': None, 'blocked': False})
            if label not in self.row_views:
                frame = tk.Frame(self.content, bg=BG)
                icon = tk.Label(frame, text=QUOTA_ICONS[label], font=self.icon_font, fg=ICON_FG,
                                bg=BG, borderwidth=0, padx=0, pady=0)
                icon.grid(row=0, column=0, padx=(0, self.px(ICON_GAP)))
                percent = tk.Label(frame, text='—', bg=BG, fg=MUTED, font=self.percent_font,
                                   borderwidth=0, padx=0, pady=0)
                frame.columnconfigure(1, minsize=self.number_width)
                percent.grid(row=0, column=1, sticky='e')
                unit = tk.Label(frame, bg=BG, fg=MUTED, font=self.unit_font, borderwidth=0, padx=0, pady=0)
                frame.columnconfigure(2, minsize=self.px(1) + self.unit_width)
                # Lower the smaller unit slightly to share the numeral baseline.
                unit.grid(row=0, column=2, sticky='w', padx=(self.px(1), 0), pady=(self.px(2), 0))
                self.row_views[label] = {'frame': frame, 'icon': icon, 'percent': percent, 'unit': unit}
            view = self.row_views[label]
            if layout_changed:
                view['frame'].grid(row=index, column=0, sticky='w')
            self.rows.append((row, view['percent']))
        if layout_changed:
            self.fit_window()

    def update_status(self):
        if self.error:
            prefix = 'STALE · ' if self.updated is not None else ''
            text, color = prefix + self.error, AMBER
        elif self.updated is None:
            text, color = 'Connecting to Codex…', MUTED
        else:
            age = max(0, int(time.time() - self.updated))
            suffix = ' · refreshing…' if self.busy else ' · auto :00'
            text = f'Updated {age}s ago' + suffix
            color = MUTED
            if self.data.get('ordinaryUsageAllowed') is False or any(row['blocked'] for row, _ in self.rows):
                text, color = 'Limit reached · ' + text, AMBER
        if self.updated is not None and time.time() - self.updated > 120 and not self.error:
            text = 'STALE · ' + text
        self.status_text = text
        self.menu.entryconfigure(0, label=text)
        stale = bool(self.error) or self.updated is not None and time.time() - self.updated > 120
        for row, percent in self.rows:
            value = row['remaining']
            number = '—' if value is None else f'{value:.0f}'
            suffix = '' if value is None else '%*' if stale else '%'
            color = quota_color(value, stale)
            if percent.cget('text') != number or percent.cget('fg') != color:
                percent.configure(text=number, fg=color)
            unit = self.row_views[row['label']]['unit']
            if unit.cget('text') != suffix or unit.cget('fg') != color:
                unit.configure(text=suffix, fg=color)

    def close(self):
        if self.closing: return
        self.closing = True
        self.save_settings()
        self.hide_tooltip()
        # The active request is bounded by its timeout. Closing its process unblocks it.
        if self.client is not None:
            self.client.shutdown()
        self.root.destroy()

    def smoke_finish(self):
        if self.closing: return
        result = {'live_data': self.updated is not None, 'error': self.error,
                  'rows': [row for row, _ in self.rows], 'topmost': bool(self.root.attributes('-topmost')),
                  'geometry': self.root.geometry()}
        result.update({'placement': self.placement, 'font_family': self.font_family,
                       'transparent_color': self.root.attributes('-transparentcolor')})
        if self.args.smoke:
            Path(self.args.smoke).write_text(json.dumps(result, indent=2), encoding='utf-8')
        if self.args.capture:
            self.capture(Path(self.args.capture))
        self.close()

    def capture(self, path):
        """Capture only this widget's own window for build verification (Pillow optional)."""
        from PIL import Image
        self.root.update()
        user32, gdi = ctypes.windll.user32, ctypes.windll.gdi32
        user32.GetDC.restype = wintypes.HDC
        gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi.CreateCompatibleDC.restype = wintypes.HDC
        gdi.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        gdi.CreateCompatibleBitmap.restype = wintypes.HBITMAP
        gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HANDLE]
        gdi.SelectObject.restype = wintypes.HANDLE
        gdi.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        gdi.DeleteObject.argtypes = [wintypes.HANDLE]
        gdi.DeleteDC.argtypes = [wintypes.HDC]
        user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
        hwnd = self.root.winfo_id()
        width, height = self.root.winfo_width(), self.root.winfo_height()
        dc = user32.GetDC(hwnd)
        mem = gdi.CreateCompatibleDC(dc)
        bitmap = gdi.CreateCompatibleBitmap(dc, width, height)
        previous = gdi.SelectObject(mem, bitmap)
        try:
            if not user32.PrintWindow(hwnd, mem, 2):
                raise RuntimeError('Window capture failed')
            info = ctypes.create_string_buffer(40)
            import struct
            info.raw = struct.pack('<IiiHHIIiiII', 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
            pixels = ctypes.create_string_buffer(width * height * 4)
            gdi.SelectObject(mem, previous)
            gdi.GetDIBits(dc, bitmap, 0, height, pixels, info, 0)
            picture = Image.frombuffer('RGB', (width, height), pixels, 'raw', 'BGRX', 0, 1).convert('RGBA')
            picture.putdata([(r, g, b, 0 if (r, g, b) == (1, 2, 3) else 255)
                             for r, g, b, _ in picture.getdata()])
            picture.save(path)
        finally:
            gdi.SelectObject(mem, previous)
            gdi.DeleteObject(bitmap)
            gdi.DeleteDC(mem)
            user32.ReleaseDC(hwnd, dc)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--smoke', help=argparse.SUPPRESS)
    parser.add_argument('--capture', help=argparse.SUPPRESS)
    parser.add_argument('--standalone', action='store_true', help='Show even when Codex is closed')
    args = parser.parse_args()
    args.follow_codex = not args.standalone and not args.smoke
    try: ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (OSError, AttributeError): pass
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    mutex = kernel.CreateMutexW(None, False, 'Local\\CodexUsageWidget_v1' + ('_smoke' if args.smoke else ''))
    if kernel.GetLastError() == 183:
        return
    try:
        root = tk.Tk()
        Widget(root, args)
        root.mainloop()
    finally:
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        if mutex: kernel.CloseHandle(mutex)


if __name__ == '__main__':
    main()
