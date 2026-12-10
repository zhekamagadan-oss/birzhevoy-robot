"""Короткие фоновые задачи для сетевых запросов — UI не ждёт HTTP."""

from __future__ import annotations

from collections.abc import Callable

from PyQt5.QtCore import QObject, QThread, pyqtSignal, pyqtSlot


class _Task(QThread):
    completed = pyqtSignal(str, object)
    failed = pyqtSignal(str, object)

    def __init__(
        self, key: str, function: Callable[[], object], parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self.key = key
        self._function = function

    def run(self) -> None:
        try:
            self.completed.emit(self.key, self._function())
        except Exception as exc:
            self.failed.emit(self.key, exc)


class AsyncRunner(QObject):
    completed = pyqtSignal(str, object)
    failed = pyqtSignal(str, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._tasks: set[_Task] = set()

    def run(self, key: str, function: Callable[[], object]) -> _Task:
        task = _Task(key, function, self)
        self._tasks.add(task)
        task.completed.connect(self.completed)
        task.failed.connect(self.failed)
        task.finished.connect(lambda task=task: self._discard(task))
        task.start()
        return task

    @pyqtSlot(object)
    def _discard(self, task: _Task) -> None:
        self._tasks.discard(task)
        task.deleteLater()

    def wait_all(self, timeout_ms: int = 10000) -> None:
        for task in list(self._tasks):
            task.wait(timeout_ms)
