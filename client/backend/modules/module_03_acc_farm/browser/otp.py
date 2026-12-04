import pyotp
import logging
logger = logging.getLogger(__name__)
def generate_totp(secret_key: str) -> str:
  clean_key = secret_key.replace(" ", "").upper()
  totp = pyotp.TOTP(clean_key)
  return totp.now()
def verify_totp(secret_key: str, code: str) -> bool:
  clean_key = secret_key.replace(" ", "").upper()
  totp = pyotp.TOTP(clean_key)
  return totp.verify(code, valid_window=1)