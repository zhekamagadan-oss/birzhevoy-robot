"""Фоновые задачи: вызовы BCS API выполняются в потоках, UI не блокируется.

Каждая задача (Task) кладёт результат/ошибку в очередь Qt; главное окно забирает
их по таймеру и обновляет интерфейс в UI-потоке.
"""

from __future__ import annotations

import queue
import threading
import traceback
from typing import Any, Callable

from PyQt5.QtCore import QTimer


class TaskResult:
    def __init__(self, name: str, value: Any = None, error: str = "", trace: str = ""):
        self.name = name
        self.value = value
        self.error = error
        self.trace = trace


class TaskRunner:
    """Запускает функцию в отдельном потоке и возвращает результат наверх в UI-поток.

    Использование:
        runner.run("quotes", lambda: client.quotes(...), on_done=..., on_error=...)
        runner.pump()  — вызывается по таймеру из UI-потока.
    """

    def __init__(self, parent_widget):
        self._results: "queue.Queue[tuple[str, TaskResult]]" = queue.Queue()
        self._handlers: dict[str, tuple[Callable | None, Callable | None]] = {}
        self._timer = QTimer(parent_widget)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self.pump)
        self._timer.start()

    def run(self, name: str, func: Callable[[], Any], *,
            on_done: Callable[[Any], None] | None = None,
            on_error: Callable[[str], None] | None = None,
            unique: bool = False) -> None:
        """Запустить задачу в потоке.

        unique=True — не запускать, если такая же задача ещё выполняется
        (защита от наложения опросов при медленной сети).
        """
        if unique and name in self._handlers:
            return
        self._handlers[name] = (on_done, on_error)

        def worker() -> None:
            try:
                value = func()
                self._results.put((name, TaskResult(name, value=value)))
            except Exception as exc:  # noqa: BLE001 — любые ошибки уходят в UI
                self._results.put((
                    name,
                    TaskResult(name, error=str(exc) or exc.__class__.__name__,
                               trace=traceback.format_exc()),
                ))

        threading.Thread(target=worker, name=f"task-{name}", daemon=True).start()

    def pump(self) -> None:
        while True:
            try:
                name, result = self._results.get_nowait()
            except queue.Empty:
                return
            handlers = self._handlers.pop(name, (None, None))
            on_done, on_error = handlers
            try:
                if result.error:
                    if on_error:
                        on_error(result.error)
                elif on_done:
                    on_done(result.value)
            except Exception:  # ошибки обработчика не должны ломать цикл событий
                traceback.print_exc()
