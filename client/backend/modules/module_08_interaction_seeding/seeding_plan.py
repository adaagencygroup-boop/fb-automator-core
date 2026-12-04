from __future__ import annotations
import random
import re
from typing import Iterable, List, Sequence, Set, Tuple
MAX_VARIANTS = 1_000_000
_INNER_GROUP = re.compile(r"\{([^{}]*)\}")
def spin(text: str, rng: random.Random | None = None) -> str:
  rng = rng or random
  out = text or ""
  for _ in range(200):
    m = _INNER_GROUP.search(out)
    if not m:
      break
    out = out[: m.start()] + rng.choice(m.group(1).split("|")) + out[m.end():]
  return re.sub(r"[ \t]{2,}", " ", out).strip()
def _parse(text: str, i: int = 0, stop: str = "") -> Tuple[int, int]:
  total = 1
  while i < len(text) and text[i] not in stop:
    if text[i] == "{":
      options_sum = 0
      i += 1
      while True:
        n, i = _parse(text, i, "|}")
        options_sum += n
        if i >= len(text):
          break
        if text[i] == "}":
          i += 1
          break
        i += 1
      total = min(MAX_VARIANTS, total * max(1, options_sum))
    else:
      i += 1
  return total, i
def count_variants(text: str) -> int:
  return _parse(text or "")[0] if (text or "").strip() else 0
def unique_comment_texts(templates: Sequence[str], k: int, rng: random.Random | None = None) -> List[str]:
  rng = rng or random
  pool = [t for t in templates if t and t.strip()]
  if not pool or k <= 0:
    return []
  possible = min(MAX_VARIANTS, sum(count_variants(t) for t in pool))
  chosen: List[str] = []
  seen: Set[str] = set()
  attempts = 0
  while len(chosen) < min(k, possible) and attempts < k * 60 + 200:
    attempts += 1
    s = spin(rng.choice(pool), rng)
    if s and s not in seen:
      seen.add(s)
      chosen.append(s)
  while len(chosen) < k:
    chosen.append(spin(rng.choice(pool), rng))
  rng.shuffle(chosen)
  return chosen
def pick_action_uids(
  used_uids: Sequence[str],
  done: Iterable[Tuple[str, str]],
  action: str,
  quota: int,
  rng: random.Random | None = None,
) -> Set[str]:
  rng = rng or random
  done_set = {u for (u, a) in done if a == action}
  eligible = [u for u in used_uids if u not in done_set]
  if not eligible:
    return set(used_uids)
  return set(rng.sample(eligible, min(max(0, int(quota)), len(eligible))))
DISTRIBUTION_ALL = "all"
DISTRIBUTION_ROTATION = "rotation"
DEFAULT_POSTS_PER_ACCOUNT = 50
MAX_POSTS_PER_ACCOUNT = 5000
def normalize_distribution(mode: str | None) -> str:
  return DISTRIBUTION_ROTATION if (mode or "").strip().lower() == DISTRIBUTION_ROTATION else DISTRIBUTION_ALL
def clamp_posts_per_account(value) -> int:
  try:
    n = int(value)
  except (TypeError, ValueError):
    n = DEFAULT_POSTS_PER_ACCOUNT
  return max(1, min(MAX_POSTS_PER_ACCOUNT, n))
def rotation_owner(idx: int, uids: Sequence[str], per_account: int) -> str:
  if not uids:
    raise ValueError("Cần ít nhất 1 nick")
  per = clamp_posts_per_account(per_account)
  return uids[(idx // per) % len(uids)]
def rotation_blocks(owners: Sequence[str]) -> List[Tuple[str, List[int]]]:
  blocks: List[Tuple[str, List[int]]] = []
  for i, uid in enumerate(owners):
    if blocks and blocks[-1][0] == uid:
      blocks[-1][1].append(i)
    else:
      blocks.append((uid, [i]))
  return blocks