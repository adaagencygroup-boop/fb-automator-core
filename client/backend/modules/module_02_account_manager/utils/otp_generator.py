import pyotp
import logging
logger = logging.getLogger(__name__)
def generate_totp(secret_key: str) -> str:
  clean_key = secret_key.replace(" ", "").upper()
  totp = pyotp.TOTP(clean_key)
  code = totp.now()
  return code
def verify_totp(secret_key: str, code: str) -> bool:
  clean_key = secret_key.replace(" ", "").upper()
  totp = pyotp.TOTP(clean_key)
  return totp.verify(code, valid_window=1)
if __name__ == "__main__":
  import sys
  if len(sys.argv) > 1:
    key = sys.argv[1]
    print(f"OTP: {generate_totp(key)}")
  else:
    print("Usage: python otp_generator.py <BASE32_SECRET_KEY>")