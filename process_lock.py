import os
from pathlib import Path
from typing import Optional

from utils.bot_helpers import get_bot_env

_DEFAULT_LOCK_FILE_PATH = Path(__file__).parent / ".bot.lock"
LOCK_FILE_PATH = _DEFAULT_LOCK_FILE_PATH


def get_lock_file_path() -> Path:
    """BOT_ENV に応じたロックファイルのパスを返す（test 時は .bot.test.lock）。"""
    if LOCK_FILE_PATH != _DEFAULT_LOCK_FILE_PATH:
        return LOCK_FILE_PATH
    if get_bot_env() == "test":
        return LOCK_FILE_PATH.with_name(".bot.test.lock")
    return LOCK_FILE_PATH


class SingleInstanceError(RuntimeError):
    """同一ディレクトリでBotプロセスが既に起動中であることを示す例外。"""


class SingleInstanceLock:
    """OSレベルのファイルロックでBotの多重起動を防止する（Windows / Linux 両対応）。"""

    def __init__(self, lock_path: Optional[Path] = None) -> None:
        self.lock_path = lock_path if lock_path is not None else get_lock_file_path()
        self._fp = None

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fp = open(self.lock_path, "a+", encoding="utf-8")
        try:
            fp.seek(0)
            if os.name == "nt":
                import msvcrt

                # 0バイトファイルでも確実にロックできるよう1バイト確保してロック
                if fp.seek(0, os.SEEK_END) == 0:
                    fp.write(" ")
                    fp.flush()
                fp.seek(0)
                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

            fp.seek(0)
            fp.truncate()
            fp.write(f"{os.getpid()}\n")
            fp.flush()
            self._fp = fp
        except OSError as exc:
            fp.close()
            raise SingleInstanceError(
                f"別のBotプロセスが既に起動中です（ロックファイル: {self.lock_path}）。"
                "二重起動を防ぐため終了します。"
            ) from exc

    def release(self) -> None:
        if self._fp is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._fp.seek(0)
                msvcrt.locking(self._fp.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fp.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._fp.close()
            self._fp = None

    def __enter__(self) -> "SingleInstanceLock":
        self.acquire()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.release()