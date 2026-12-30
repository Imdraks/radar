"""IBAN normalization and format checks shared by billing and SEPA mandates."""

import re


INVALID_IBAN_MESSAGE = (
    "IBAN invalide. Recopiez l’IBAN complet figurant sur le RIB. "
    "Un IBAN français commence par FR et contient 27 caractères, espaces exclus."
)


def normalize_iban(value: str) -> str:
    return re.sub(r"\s+", "", value).upper()


def valid_iban(iban: str) -> bool:
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", iban):
        return False
    if iban.startswith("FR") and not re.fullmatch(r"FR[0-9]{12}[A-Z0-9]{11}[0-9]{2}", iban):
        return False
    digits = "".join(c if c.isdigit() else str(ord(c) - 55) for c in iban[4:] + iban[:4])
    return int(digits) % 97 == 1
