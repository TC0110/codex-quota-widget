"""Read Windows power status without starting a background process."""

import ctypes
from ctypes import wintypes


class SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ('ac_line_status', wintypes.BYTE),
        ('battery_flag', wintypes.BYTE),
        ('battery_life_percent', wintypes.BYTE),
        ('system_status_flag', wintypes.BYTE),
        ('battery_life_time', wintypes.DWORD),
        ('battery_full_life_time', wintypes.DWORD),
    ]


def should_pause_for_power():
    status = SystemPowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return False
    # AC line status 255 means unknown. Pause only on confirmed battery
    # power or when Windows reports that its saver is active.
    return status.ac_line_status == 0 or status.system_status_flag == 1
