import math
import random
import time
from typing import Optional, Tuple, Dict, Any
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
class HumanInteraction:
  def __init__(self, driver: WebDriver):
    self.driver = driver
    self._current_x = float(random.randint(100, 300))
    self._current_y = float(random.randint(100, 300))
  @staticmethod
  def _cubic_bezier_point(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    p3: Tuple[float, float],
    t: float
  ) -> Tuple[float, float]:
    u = 1.0 - t
    tt = t * t
    uu = u * u
    uuu = uu * u
    ttt = tt * t
    x = uuu * p0[0] + 3 * uu * t * p1[0] + 3 * u * tt * p2[0] + ttt * p3[0]
    y = uuu * p0[1] + 3 * uu * t * p1[1] + 3 * u * tt * p2[1] + ttt * p3[1]
    return x, y
  @staticmethod
  def _ease_in_out(t: float) -> float:
    return 3 * (t ** 2) - 2 * (t ** 3)
  def _generate_control_points(
    self,
    start: Tuple[float, float],
    end: Tuple[float, float]
  ) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    distance = math.hypot(dx, dy)
    deviation = max(20.0, min(distance * 0.4, 250.0))
    perp_x = -dy / (distance + 1e-6)
    perp_y = dx / (distance + 1e-6)
    side1 = random.choice([-1, 1]) * random.uniform(0.3, 1.0) * deviation
    side2 = random.choice([-1, 1]) * random.uniform(0.2, 0.8) * deviation
    p1_x = start[0] + dx * random.uniform(0.2, 0.4) + perp_x * side1
    p1_y = start[1] + dy * random.uniform(0.2, 0.4) + perp_y * side1
    p2_x = start[0] + dx * random.uniform(0.6, 0.8) + perp_x * side2
    p2_y = start[1] + dy * random.uniform(0.6, 0.8) + perp_y * side2
    return (p1_x, p1_y), (p2_x, p2_y)
  def _dispatch_mouse_event(self, event_type: str, x: float, y: float, button: str = "none"):
    try:
      params = {
        "type": event_type,
        "x": int(x),
        "y": int(y),
      }
      if event_type in ("mousePressed", "mouseReleased"):
        params["button"] = button
        params["clickCount"] = 1
      self.driver.execute_cdp_cmd("Input.dispatchMouseEvent", params)
    except Exception:
      pass
  def move_mouse_to(self, element: WebElement, deviation_ratio: float = 0.8) -> Tuple[float, float]:
    rect = element.rect
    elem_x = rect['x']
    elem_y = rect['y']
    width = rect['width']
    height = rect['height']
    padding_x = width * (1.0 - deviation_ratio) / 2
    padding_y = height * (1.0 - deviation_ratio) / 2
    target_x = elem_x + padding_x + random.random() * (width * deviation_ratio)
    target_y = elem_y + padding_y + random.random() * (height * deviation_ratio)
    start = (self._current_x, self._current_y)
    end = (target_x, target_y)
    p1, p2 = self._generate_control_points(start, end)
    distance = math.hypot(end[0] - start[0], end[1] - start[1])
    steps = int(max(25, min(distance / 12.0, 85)))
    total_duration = random.uniform(0.35, 0.65) + (distance / 1200.0) * random.uniform(0.3, 0.6)
    base_step_delay = total_duration / steps
    for step in range(steps + 1):
      raw_t = step / float(steps)
      t = self._ease_in_out(raw_t)
      bx, by = self._cubic_bezier_point(start, p1, p2, end, t)
      dampening = 1.0 - (raw_t * 0.7)
      jitter_x = random.uniform(-1.5, 1.5) * dampening
      jitter_y = random.uniform(-1.5, 1.5) * dampening
      curr_x = bx + jitter_x
      curr_y = by + jitter_y
      self._dispatch_mouse_event("mouseMoved", curr_x, curr_y)
      self._current_x = curr_x
      self._current_y = curr_y
      step_sleep = base_step_delay * random.uniform(0.7, 1.3)
      time.sleep(max(0.003, step_sleep))
    self._dispatch_mouse_event("mouseMoved", target_x, target_y)
    self._current_x = target_x
    self._current_y = target_y
    return target_x, target_y
  def click(self, element: WebElement, pre_delay_range: Tuple[float, float] = (0.12, 0.38)):
    try:
      try:
        self.driver.execute_script(
          "arguments[0].scrollIntoView({block:'center', inline:'nearest'});",
          element,
        )
      except Exception:
        pass
      target_x, target_y = self.move_mouse_to(element)
      time.sleep(random.uniform(*pre_delay_range))
      self._dispatch_mouse_event("mousePressed", target_x, target_y, button="left")
      time.sleep(random.uniform(0.06, 0.14))
      self._dispatch_mouse_event("mouseReleased", target_x, target_y, button="left")
      try:
        self.driver.execute_script(
          """
                    const el = arguments[0];
                    if (!el) return;
                    try {
                        ['pointerdown','mousedown','pointerup','mouseup','click'].forEach(evt => {
                            el.dispatchEvent(new MouseEvent(evt, {bubbles:true, cancelable:true, view:window}));
                        });
                    } catch (e) {}
                    try { el.click(); } catch (e2) {}
                    """,
          element,
        )
      except Exception:
        try:
          element.click()
        except Exception:
          pass
    except Exception:
      try:
        self.driver.execute_script("arguments[0].click();", element)
      except Exception:
        try:
          element.click()
        except Exception:
          pass
    time.sleep(random.uniform(0.15, 0.35))
  def scroll_page(self, total_pixels: int):
    direction = 1 if total_pixels >= 0 else -1
    remaining = abs(total_pixels)
    while remaining > 0:
      chunk = min(remaining, random.randint(60, 180))
      step_pixels = chunk * direction
      self.driver.execute_script(f"window.scrollBy({{top: {step_pixels}, left: 0, behavior: 'smooth'}});")
      remaining -= chunk
      self._current_y = max(50.0, self._current_y - (step_pixels * 0.1))
      if random.random() < 0.15 and remaining > 100:
        back_pixels = int(random.randint(25, 65) * -direction)
        time.sleep(random.uniform(0.18, 0.42))
        self.driver.execute_script(f"window.scrollBy({{top: {back_pixels}, left: 0, behavior: 'smooth'}});")
        remaining += abs(back_pixels)
      time.sleep(random.uniform(0.04, 0.16))
    time.sleep(random.uniform(0.4, 0.85))
  def human_type(self, element: WebElement, text: str, mistake_rate: float = 0.015):
    try:
      self.driver.execute_script(
        """
                const el = arguments[0];
                if (!el) return;
                el.scrollIntoView({block:'center', inline:'nearest'});
                try { el.focus({preventScroll:true}); } catch (e) { try { el.focus(); } catch (e2) {} }
                try { el.click(); } catch (e) {}
                """,
        element,
      )
    except Exception:
      try:
        self.click(element)
      except Exception:
        pass
    time.sleep(random.uniform(0.1, 0.25))
    def _insert(chunk: str) -> bool:
      if not chunk:
        return True
      try:
        self.driver.execute_cdp_cmd("Input.insertText", {"text": chunk})
        return True
      except Exception:
        try:
          element.send_keys(chunk)
          return True
        except Exception:
          return False
    i = 0
    n = len(text or "")
    while i < n:
      ch = text[i]
      if mistake_rate > 0 and random.random() < mistake_rate and ch.isalnum():
        wrong_ch = random.choice("asdfghjklqwerty")
        _insert(wrong_ch)
        time.sleep(random.uniform(0.12, 0.25))
        try:
          element.send_keys("\b")
        except Exception:
          try:
            self.driver.execute_cdp_cmd(
              "Input.dispatchKeyEvent",
              {"type": "keyDown", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8},
            )
            self.driver.execute_cdp_cmd(
              "Input.dispatchKeyEvent",
              {"type": "keyUp", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8},
            )
          except Exception:
            pass
        time.sleep(random.uniform(0.08, 0.16))
      if ord(ch) > 0xFFFF:
        _insert(ch)
        i += 1
      else:
        take = random.randint(1, 3)
        end = i + 1
        while end < n and end - i < take and ord(text[end]) <= 0xFFFF:
          end += 1
        chunk = text[i:end]
        _insert(chunk)
        i = end
      time.sleep(random.uniform(0.02, 0.07))