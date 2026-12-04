from typing import Optional
from selenium import webdriver
from modules.module_02_account_manager.automation.browser_manager import (
  create_driver,
  get_profile_path,
  close_driver_for_uid,
)
def safe_close_driver(driver: Optional[webdriver.Chrome], uid: Optional[str] = None) -> None:
  if not driver:
    return
  try:
    driver.quit()
  except Exception:
    pass
  if uid:
    try:
      close_driver_for_uid(uid)
    except Exception:
      pass
__all__ = [
  "create_driver",
  "safe_close_driver",
  "get_profile_path",
  "close_driver_for_uid",
]