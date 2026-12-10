"""Связь с Android (ТЗ 2.4 / 2.5 / Приложение A).

Реализация ПЕРВОЙ рабочей версии — ДЕМО/заглушка: кнопки «Запуск сервера» и
«Присоединиться к серверу» показывают состояния и проект QR/кода сопряжения, но
НЕ открывают порт и НЕ передают команды. Настоящий control backend должен работать
поверх VPN, с защищённым транспортом, короткоживущим сопряжением и аутентификацией
(см. ТЗ 2.4). Ключ БКС остаётся на desktop и никогда не передаётся Android-клиенту.

QR-код: при наличии библиотеки `qrcode` генерируется PNG; иначе — текстовый блок
с VPN-адресом и одноразовым кодом (фолбэк).
"""

from __future__ import annotations

import secrets
import string
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class ServerState(str, Enum):
    OFF = "выключен"
    STARTING = "запускается"
    RUNNING = "работает"
    ERROR = "ошибка"


@dataclass
class PairingSession:
    code: str
    vpn_address: str
    created_at: str
    expired: bool = False


def generate_pairing_code(length: int = 8) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def build_qr_payload(vpn_address: str, code: str) -> str:
    """Полезная нагрузка для QR: VPN-адрес + одноразовый код. Не содержит секретов БКС."""
    return f"birzhevoy://pair?host={vpn_address}&code={code}"


def render_qr(payload: str, out_path: Optional[str] = None) -> Optional[str]:
    """Вернуть путь к PNG с QR при наличии библиотеки qrcode; иначе — текстовый блок."""
    try:
        import qrcode  # type: ignore
        img = qrcode.make(payload)
        path = out_path or "pairing_qr.png"
        img.save(path)
        return path
    except Exception:
        # текстовый фолбэк (псевдографика не обязательна; выводим полезную нагрузку)
        return None


class AndroidLink:
    """Демо-контроллер связи с Android. Не биндит сокет, не передаёт команд."""

    def __init__(self):
        self.state = ServerState.OFF
        self.pairing: Optional[PairingSession] = None
        self.paired_devices: list[str] = []
        self.vpn_address = "10.8.0.2"  # проектный VPN-адрес desktop (настроить отдельно)
        self._error: Optional[str] = None

    def start_server(self) -> ServerState:
        """Демо: не открывает порт. Переводит состояние в RUNNING и готовит код сопряжения."""
        self.state = ServerState.STARTING
        # эмуляция запуска
        self.pairing = PairingSession(
            code=generate_pairing_code(),
            vpn_address=self.vpn_address,
            created_at=_now_iso())
        self.state = ServerState.RUNNING
        self._error = None
        return self.state

    def stop_server(self) -> ServerState:
        self.state = ServerState.OFF
        self.pairing = None
        return self.state

    def fail(self, message: str) -> ServerState:
        self.state = ServerState.ERROR
        self._error = message
        return self.state

    def revoke_device(self, device_id: str) -> bool:
        if device_id in self.paired_devices:
            self.paired_devices.remove(device_id)
            return True
        return False

    def qr_payload(self) -> Optional[str]:
        if not self.pairing:
            return None
        return build_qr_payload(self.pairing.vpn_address, self.pairing.code)

    @property
    def status_text(self) -> str:
        if self.state == ServerState.ERROR and self._error:
            return f"{self.state.value}: {self._error}"
        return self.state.value


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
