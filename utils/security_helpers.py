import re
import time
from typing import Callable

# 連続改行を最大2個（空行1行）に圧縮するためのパターン
_EXCESSIVE_NEWLINES_RE = re.compile(r"\n{3,}")

# 表示崩れ・なりすまし（右から左への文字反転等）に使われる制御文字
_BIDI_AND_CONTROL_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200e\u200f\u202a-\u202e\u2066-\u2069]"
)

FORM_COOLDOWN_SECONDS = 30.0
DEPLOY_COOLDOWN_SECONDS = 10.0


def sanitize_submission_text(
    text: str,
    *,
    max_length: int = 1000,
    fallback: str = "",
) -> str:
    """フォーム入力文の改行爆弾・制御文字・文字数超過を正規化して安全化する。"""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _BIDI_AND_CONTROL_RE.sub("", cleaned)
    cleaned = _EXCESSIVE_NEWLINES_RE.sub("\n\n", cleaned)
    cleaned = cleaned.strip()
    if not cleaned:
        return fallback
    # Discord Embed フィールド値の上限（1024文字）を超えないよう強制キャップ
    safe_limit = min(max_length, 1024)
    if len(cleaned) > safe_limit:
        cleaned = cleaned[: safe_limit - 1] + "…"
    return cleaned


class CooldownTracker:
    """(scope, guild_id, user_id) 単位のインメモリ・クールダウン管理。"""

    def __init__(
        self,
        cooldown_seconds: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_entries: int = 10_000,
    ) -> None:
        self.cooldown_seconds = float(cooldown_seconds)
        self._clock = clock
        self._max_entries = max_entries
        self._timestamps: dict[tuple[str, int, int], float] = {}

    def _prune_expired(self, now: float) -> None:
        expired = [
            key
            for key, last_ts in self._timestamps.items()
            if (now - last_ts) >= self.cooldown_seconds
        ]
        for key in expired:
            self._timestamps.pop(key, None)

    def check_remaining(self, scope: str, guild_id: int, user_id: int) -> float:
        """クールダウン残り秒数を返す（利用可能なら 0.0）。"""
        if self.cooldown_seconds <= 0:
            return 0.0
        now = self._clock()
        key = (scope, guild_id, user_id)
        last_ts = self._timestamps.get(key)
        if last_ts is None:
            return 0.0
        remaining = self.cooldown_seconds - (now - last_ts)
        if remaining <= 0:
            self._timestamps.pop(key, None)
            return 0.0
        return remaining

    def record(self, scope: str, guild_id: int, user_id: int) -> None:
        """操作完了時刻を記録する。"""
        if self.cooldown_seconds <= 0:
            return
        now = self._clock()
        if len(self._timestamps) >= self._max_entries:
            self._prune_expired(now)
        self._timestamps[(scope, guild_id, user_id)] = now

    def clear(self) -> None:
        """テストや初期化用に記録をすべてクリアする。"""
        self._timestamps.clear()


form_cooldown = CooldownTracker(FORM_COOLDOWN_SECONDS)
deploy_cooldown = CooldownTracker(DEPLOY_COOLDOWN_SECONDS)