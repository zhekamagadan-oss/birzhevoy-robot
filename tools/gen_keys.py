#!/usr/bin/env python3
"""Генерация собственной пары ключей для подписи релизов (Ed25519).

Приватный ключ сохраняется ВНЕ репозитория (birzhevoy_keys/). Публичный выводится на
экран — его нужно вставить в config.UPDATE_TRUSTED_PUBLIC_KEY_PEM, заменив демо-ключ.
Приватный ключ держите отдельно от публичного сервера релизов и приложения.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

KEY_DIR = Path("/home/user/birzhevoy_keys")
KEY_DIR.mkdir(parents=True, exist_ok=True)
PRIV = KEY_DIR / "update_signing_ed25519.pem"

if PRIV.exists():
    print("Ключ уже существует:", PRIV, "\nУдалите его вручную, чтобы пересоздать.")
    sys.exit(1)

priv = Ed25519PrivateKey.generate()
PRIV.write_bytes(priv.private_bytes(serialization.Encoding.PEM,
              serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
pub = priv.public_key().public_bytes(serialization.Encoding.PEM,
       serialization.PublicFormat.SubjectPublicKeyInfo)
print("Приватный ключ (НЕ коммитьте!):", PRIV)
print("\nПубличный ключ — вставьте в config.UPDATE_TRUSTED_PUBLIC_KEY_PEM:\n")
print(pub.decode())
