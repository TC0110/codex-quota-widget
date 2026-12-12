"""Detect Codex desktop windows, excluding CLI processes and this widget."""
import ctypes
from ctypes import wintypes


def is_codex_desktop_image(path):
    path = path.replace('/', '\\').lower()
    return ('\\windowsapps\\openai.codex_' in path
            and path.endswith(('\\app\\chatgpt.exe', '\\app\\codex.exe')))


def codex_is_open():
    """Minimized windows count as open; hidden background processes do not."""
    user32, kernel = ctypes.windll.user32, ctypes.windll.kernel32
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    found = False
    checked = {}

    def visit(hwnd, _):
        nonlocal found
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in checked:
            checked[pid.value] = False
            process = kernel.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
            if process:
                try:
                    size = wintypes.DWORD(32768)
                    buffer = ctypes.create_unicode_buffer(size.value)
                    if kernel.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
                        checked[pid.value] = is_codex_desktop_image(buffer.value)
                finally:
                    kernel.CloseHandle(process)
        if checked[pid.value]:
            found = True
            return False
        return True

    user32.EnumWindows(callback_type(visit), 0)
    return found
