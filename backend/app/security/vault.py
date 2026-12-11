"""Coffre de secrets : chiffrement Fernet (AES-128-CBC + HMAC), clés distinctes de la clé de signature des jetons."""
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from fastapi import Depends
from app.core.config import Settings, get_settings


class VaultError(Exception):
    pass


class Vault:
    def __init__(self, keys: list[str]):
        if not keys:
            raise VaultError("Coffre de secrets non configuré (ELYSION_VAULT_KEYS)")
        try:
            self._f = MultiFernet([Fernet(k.encode()) for k in keys])
        except (ValueError, TypeError) as e:
            raise VaultError("Clé de coffre invalide (générez-en une : python -m app.cli gen-vault-key)") from e

    def encrypt(self, plaintext: str) -> str:
        return self._f.encrypt(plaintext.encode()).decode()

    def decrypt(self, token: str) -> str:
        try:
            return self._f.decrypt(token.encode()).decode()
        except InvalidToken as e:
            raise VaultError("Secret illisible : clé de coffre modifiée ou donnée corrompue") from e

    def rotate(self, token: str) -> str:
        """Rechiffre avec la clé la plus récente."""
        try:
            return self._f.rotate(token.encode()).decode()
        except InvalidToken as e:
            raise VaultError("Secret illisible : clé de coffre modifiée ou donnée corrompue") from e


def new_key() -> str:
    return Fernet.generate_key().decode()


def get_vault(s: Settings = Depends(get_settings)) -> Vault | None:
    keys = [k.strip() for k in s.vault_keys.split(",") if k.strip()]
    return Vault(keys) if keys else None
