"""A single, temporary line on the terminal. Progress must never be part of the answer."""
from urllib.parse import urlsplit
import os
import sys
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
            self.stream.write(CLEAR)
            self.stream.flush()
            self.last = None

    def items(self, step, items):
        self.show(step, 0, len(items))
        for count, item in enumerate(items, 1):
            yield item
            self.show(step, count, len(items))

    def watch(self, step, urls, sizes):
        """Poll files written by curl or pacman while its stdout and stderr stay private."""
        if not self.stream:
            return None
        last_byte = time.monotonic()
        previous = 0

        def update():
            nonlocal last_byte, previous
            amounts = sizes()
            received = sum(amounts.values())
            now = time.monotonic()
            if received > previous:
                last_byte = now
            previous = received
            waiting = ""
            if now - last_byte >= 10:
                # Curl starts the first requests together. Never show credentials, paths or control characters.
                pending = [url for name, url in urls.items() if not amounts.get(name)] or urls.values()
                hosts = dict.fromkeys(urlsplit(url).hostname for url in pending)
                waiting = ", ".join(h for h in hosts if h and h.isascii() and h.isprintable())
            self.show(step, sum(amounts.get(name, 0) > 0 for name in urls), len(urls), waiting, received)

        update()
        return update


quiet = Progress()
