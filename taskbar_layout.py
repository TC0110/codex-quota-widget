"""Read the Windows taskbar placement without changing Explorer or reserving space."""
import ctypes
from ctypes import wintypes


def anchor_position(rect, width, height, margin):
    left, top, right, bottom = rect
    return left + margin, top + max(0, (bottom - top - height) // 2)


def covers_monitor(window, monitor):
    return (window[0] <= monitor[0] and window[1] <= monitor[1]
            and window[2] >= monitor[2] and window[3] >= monitor[3])


def is_fullscreen_app(window, monitor, window_class):
    # Explorer's desktop covers a monitor too, but leaves the taskbar available.
    return (window_class not in {'Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd'}
            and covers_monitor(window, monitor))


def taskbar_precedes_window(taskbar, window, get_previous, limit=1024):
    """Return whether the taskbar occurs above a window in the Z order."""
    taskbar = getattr(taskbar, 'value', taskbar)
    window = getattr(window, 'value', window)
    current = get_previous(window)
    for _ in range(limit):
        current = getattr(current, 'value', current)
        if not current:
            return False
        if current == taskbar:
            return True
        current = get_previous(current)
    return False


def restore_widget_above_taskbar(taskbar, window):
    """Raise a docked widget only when Explorer currently obscures it."""
    user = ctypes.windll.user32
    user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetAncestor.restype = wintypes.HWND
    window = user.GetAncestor(window, 2)  # Tk's winfo_id() is the child, not its top-level wrapper.
    if not window:
        return False
    user.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetWindow.restype = wintypes.HWND
    if not taskbar_precedes_window(taskbar, window,
                                   lambda hwnd: user.GetWindow(hwnd, 3)):
        return False
    user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.UINT]
    flags = 0x0001 | 0x0002 | 0x0010 | 0x0200  # NOMOVE | NOSIZE | NOACTIVATE | NOOWNERZORDER
    return bool(user.SetWindowPos(window, wintypes.HWND(-1), 0, 0, 0, 0, flags))


def pointer_in_window(window):
    """Hover the full rectangle, including color-key gaps, unless obscured."""
    user = ctypes.windll.user32
    user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetAncestor.restype = wintypes.HWND
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user.WindowFromPoint.argtypes = [wintypes.POINT]
    user.WindowFromPoint.restype = wintypes.HWND
    user.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetWindow.restype = wintypes.HWND
    window = user.GetAncestor(window, 2)
    bounds, point = wintypes.RECT(), wintypes.POINT()
    if (not window or not user.IsWindowVisible(window)
            or not user.GetWindowRect(window, ctypes.byref(bounds))
            or not user.GetCursorPos(ctypes.byref(point))):
        return False
    if not (bounds.left <= point.x < bounds.right and bounds.top <= point.y < bounds.bottom):
        return False
    # Gaps hit the window underneath. Reject hits on a window above the widget
    # (for example when Always on top is off and another application covers it).
    hit = user.GetAncestor(user.WindowFromPoint(point), 2)
    return bool(hit and (hit == window or not taskbar_precedes_window(
        hit, window, lambda hwnd: user.GetWindow(hwnd, 3))))


def taskbar_state():
    user = ctypes.windll.user32
    user.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user.FindWindowW.restype = wintypes.HWND
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user.MonitorFromWindow.restype = wintypes.HANDLE

    class MonitorInfo(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT),
                    ('work', wintypes.RECT), ('flags', wintypes.DWORD)]

    user.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
    taskbar = user.FindWindowW('Shell_TrayWnd', None)
    bounds = wintypes.RECT()
    if not taskbar or not user.GetWindowRect(taskbar, ctypes.byref(bounds)):
        return None
    info = MonitorInfo()
    info.size = ctypes.sizeof(info)
    monitor = user.MonitorFromWindow(taskbar, 2)
    if not user.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return None
    rect = lambda r: (r.left, r.top, r.right, r.bottom)
    foreground = user.GetForegroundWindow()
    foreground_bounds = wintypes.RECT()
    foreground_class = ctypes.create_unicode_buffer(256)
    if foreground:
        user.GetClassNameW(foreground, foreground_class, len(foreground_class))
    fullscreen = (foreground and foreground != taskbar
                  and user.GetWindowRect(foreground, ctypes.byref(foreground_bounds))
                  and is_fullscreen_app(rect(foreground_bounds), rect(info.monitor), foreground_class.value))
    visible_rect = (max(bounds.left, info.monitor.left), max(bounds.top, info.monitor.top),
                    min(bounds.right, info.monitor.right), min(bounds.bottom, info.monitor.bottom))
    return {'handle': taskbar, 'rect': rect(bounds), 'visible_rect': visible_rect,
            'monitor': rect(info.monitor), 'work': rect(info.work),
            'visible': bool(user.IsWindowVisible(taskbar)), 'fullscreen': bool(fullscreen)}
