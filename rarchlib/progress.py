"""A single, temporary line on the terminal. Progress must never be part of the answer."""
from urllib.parse import urlsplit
import os
import time

CLEAR = "\r\033[2K"


class Progress:
    def __init__(self, stream=None):
        self.stream = stream if (stream and stream.isatty() and "NO_COLOR" not in os.environ
                                 and os.environ.get("TERM") != "dumb") else None
        self.received = 0
        self.last = None
        self.next = 0

    def show(self, step, count=0, total=1, waiting="", extra=0):
        if not self.stream:
            return
        now = time.monotonic()
        if step == self.last and now < self.next and count < total and not waiting:
            return
        self.next = now + 0.15
        self.last = step
        prefix = f"waiting for {waiting}  " if waiting else ""
        line = f"{prefix}{step}  {count}/{total}  {self.received + extra:,} B"
        try:
            width = os.get_terminal_size(self.stream.fileno()).columns or 80
            self.stream.write(CLEAR + line[:width - 1])
            self.stream.flush()
        except OSError:
            self.stream = None

    def clear(self):
        if self.stream and self.last:
            try:
                self.stream.write(CLEAR)
                self.stream.flush()
            except OSError:
                self.stream = None
            self.last = None

    def items(self, step, items):
        self.show(step, 0, len(items))
        for count, item in enumerate(items, 1):
            yield item
            self.show(step, count, len(items))

    def watch(self, step, urls, sizes, expected=None):
        """Poll files written by curl or pacman while its stdout and stderr stay private."""
        if not self.stream:
            return None
        last_byte = time.monotonic()
        previous = {}
        expected = expected or {}

        def update():
            nonlocal last_byte, previous
            amounts = sizes()
            received = sum(amounts.values())
            now = time.monotonic()
            if any(n > previous.get(key, 0) for key, n in amounts.items()):
                last_byte = now
            previous = amounts.copy()
            pending = [key for key in urls if amounts.get(key, 0) < expected.get(key, 1)]
            waiting = ""
            if now - last_byte >= 10:
                # Put a stalled partial transfer ahead of requests still in the queue.
                pending.sort(key=lambda key: not amounts.get(key))
                hosts = {}
                for key in pending:
                    try:
                        host = urlsplit(urls[key]).hostname
                    except ValueError:
                        continue
                    if host and host.isascii() and host.isprintable():
                        hosts[host] = None
                waiting = ", ".join(hosts)
            self.show(step, len(urls) - len(pending), len(urls), waiting, received)

        update()
        return update


quiet = Progress()
