"""Read-only Codex app-server client. Never reads or logs authentication tokens."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time


class UsageError(Exception):
    pass


def find_codex() -> list[str]:
    """Prefer the native CLI so no shell or console window is needed."""
    native = shutil.which('codex.exe')
    if native:
        return [native]
    npm = Path(os.environ.get('APPDATA', str(Path.home() / 'AppData/Roaming'))) / 'npm/node_modules/@openai/codex'
    arch = 'arm64' if os.environ.get('PROCESSOR_ARCHITECTURE', '').upper() == 'ARM64' else 'x64'
    package = npm / f'node_modules/@openai/codex-win32-{arch}/vendor'
    if package.exists():
        candidates = sorted(package.glob('*/bin/codex.exe'))
        if candidates:
            return [str(candidates[0])]
    node = shutil.which('node.exe') or shutil.which('node')
    if node and (npm / 'bin/codex.js').is_file():
        return [node, str(npm / 'bin/codex.js')]
    raise UsageError('Codex CLI missing. Install it, then reopen this widget.')


class UsageClient:
    def __init__(self, command=None, timeout=25):
        self.command = command
        self.timeout = timeout
        self.process = None
        self.messages = None
        self.next_id = 0
        self.lock = threading.Lock()
        self.lifecycle = threading.Lock()
        self.stopped = threading.Event()

    @staticmethod
    def _read(stream, inbox):
        try:
            for line in stream:
                try:
                    msg = json.loads(line)
                    # Only request replies are needed; discard notifications.
                    if isinstance(msg, dict) and 'id' in msg:
                        inbox.put(msg)
                except ValueError:
                    continue
        finally:
            inbox.put(None)
            stream.close()

    def _send(self, msg):
        self.process.stdin.write(json.dumps(msg) + '\n')
        self.process.stdin.flush()

    def _call(self, method, params=None):
        self.next_id += 1
        request = {'id': self.next_id, 'method': method}
        if params is not None:
            request['params'] = params
        self._send(request)
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise UsageError('Request timed out. Retrying automatically.')
            try:
                msg = self.messages.get(timeout=remaining)
            except queue.Empty:
                raise UsageError('Request timed out. Retrying automatically.') from None
            if msg is None:
                raise UsageError('Codex connection closed. Retrying automatically.')
            if msg.get('id') != request['id']:
                # Respond safely to any unexpected server request.
                if 'method' in msg:
                    self._send({'id': msg['id'], 'error': {'code': -32601, 'message': 'Unsupported method'}})
                continue
            if 'error' in msg:
                # Do not expose arbitrary server messages, which can contain private data.
                error = msg.get('error') or {}
                message = str(error.get('message', '')).lower()
                if any(word in message for word in ('auth', 'login', 'sign in', 'unauthorized', '401')):
                    raise UsageError('Sign in with ChatGPT in Codex, then refresh.')
                raise UsageError('Usage unavailable. A network connection and Codex sign-in are required.')
            result = msg.get('result')
            if not isinstance(result, dict):
                raise UsageError('Codex returned an unexpected response.')
            return result

    def _connect(self):
        command = self.command or find_codex()
        inbox = queue.Queue()
        with self.lifecycle:
            if self.stopped.is_set():
                raise UsageError('Widget closed.')
            self.process = subprocess.Popen(
                command + ['app-server', '--stdio'], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                encoding='utf-8', errors='replace', bufsize=1,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            stream = self.process.stdout
        self.messages = inbox
        threading.Thread(target=self._read, args=(stream, inbox), daemon=True).start()
        self._call('initialize', {'clientInfo': {
            'name': 'codex_usage_widget', 'title': 'Codex Usage Widget', 'version': '1.0.0'}})
        self._send({'method': 'initialized', 'params': {}})

    def fetch(self):
        with self.lock:
            try:
                if self.stopped.is_set():
                    raise UsageError('Widget closed.')
                if self.process is None or self.process.poll() is not None:
                    self.close()
                    self._connect()
                return self._call('account/rateLimits/read', {'excludeResetCreditDetails': True})
            except Exception as exc:
                self.close()
                if isinstance(exc, UsageError):
                    raise
                raise UsageError('Cannot connect to Codex. Retrying automatically.') from None

    def close(self):
        with self.lifecycle:
            process, self.process = self.process, None
        if process is not None:
            try:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=2)
                if process.stdin:
                    process.stdin.close()
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass

    def shutdown(self):
        self.stopped.set()
        self.close()


def duration_label(minutes, fallback):
    if not isinstance(minutes, (int, float)) or isinstance(minutes, bool) or minutes <= 0:
        return fallback
    if minutes == 10080:
        return 'Weekly'
    if minutes % 1440 == 0:
        return f'{minutes / 1440:g}-day'
    if minutes % 60 == 0:
        return f'{minutes / 60:g}-hour'
    return f'{minutes:g}-min'


def usage_rows(data):
    buckets = data.get('rateLimitsByLimitId')
    if not isinstance(buckets, dict) or not buckets:
        legacy = data.get('rateLimits')
        buckets = {'codex': legacy} if isinstance(legacy, dict) else {}
    rows = []
    for key in sorted(buckets, key=lambda k: (k != 'codex', k)):
        bucket = buckets[key]
        if not isinstance(bucket, dict):
            continue
        name = bucket.get('limitName') or ('Codex' if key == 'codex' else key)
        for field, fallback in (('primary', 'Primary'), ('secondary', 'Secondary')):
            window = bucket.get(field)
            if not isinstance(window, dict):
                continue
            used = window.get('usedPercent')
            valid = isinstance(used, (int, float)) and not isinstance(used, bool) and math.isfinite(used)
            rows.append({
                'bucket': str(name), 'label': duration_label(window.get('windowDurationMins'), fallback),
                'remaining': max(0., min(100., 100. - used)) if valid else None,
                'reset': window.get('resetsAt'),
                'blocked': bool(bucket.get('rateLimitReachedType')) or bucket.get('spendControlReached') is True,
            })
    return rows


def reset_label(timestamp, now=None):
    if not isinstance(timestamp, (int, float)) or isinstance(timestamp, bool) or not math.isfinite(timestamp):
        return 'Reset time unavailable'
    seconds = timestamp - (time.time() if now is None else now)
    if seconds <= 0:
        return 'Reset due · awaiting update'
    minutes = math.ceil(seconds / 60)
    days, minutes = divmod(minutes, 1440)
    hours, minutes = divmod(minutes, 60)
    if days:
        value = f'{days}d {hours}h'
    elif hours:
        value = f'{hours}h {minutes:02d}m'
    else:
        value = f'{minutes}m'
    return f'Resets in {value}'
