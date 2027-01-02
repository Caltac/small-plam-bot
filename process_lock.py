import os
import sys
from pathlib import Path
from typing import IO, Optional

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

LOCK_FILE_PATH = Path(__file__).parent / ".bot.lock"


class SingleInstanceError(RuntimeError):
    """同一ディレクトリ内での多重起動を検知した際に送出する例外。"""


class SingleInstanceLock:
    """OSレベルのファイルロックで同一マシン内の多重起動を防ぐ。"""

    def __init__(self, lock_path: Path = LOCK_FILE_PATH) -> None:
        self.lock_path = lock_path
        self._file: Optional[IO[str]] = None

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fp = self.lock_path.open("a+", encoding="utf-8")
        try:
            fp.seek(0)
            if sys.platform == "win32":
                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            fp.close()
            raise SingleInstanceError(
                f"Botはすでに起動中です（ロックファイル: {self.lock_path}）。"
                "二重応答や設定破損を防ぐため起動を中止します。"
            ) from exc

        fp.seek(0)
        fp.truncate()
        fp.write(f"{os.getpid()}\n")
        fp.flush()
        self._file = fp

    def release(self) -> None:
        if self._file is None:
            return
        try:
            self._file.seek(0)
            if sys.platform == "win32":
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._file.close()
            self._file = None

    def __enter__(self) -> "SingleInstanceLock":
        self.acquire()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.release()