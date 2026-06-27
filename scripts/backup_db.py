"""渥古灯饰 — 数据库自动备份脚本

用 SQLite 官方在线备份 API（connection.backup）生成带时间戳的副本，
比直接复制 .db 文件安全：即使程序正在写入也不会备出损坏的库。

用法：
    python scripts/backup_db.py                 # 备份默认库，保留最近14份
    python scripts/backup_db.py --keep 30       # 保留最近30份
    python scripts/backup_db.py --db other.db --out-dir /path/to/backups

可配合 crontab 每日定时备份，例如每天凌晨3点：
    0 3 * * * cd /项目路径 && .venv/bin/python scripts/backup_db.py >> data/backups/backup.log 2>&1
"""

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent


class BackupError(Exception):
    """备份过程中的可预期错误（源库不存在、备份写入失败等）"""


def backup_database(db_path: Path, out_dir: Path, keep: int) -> Path:
    """生成一份带时间戳的数据库备份，并按保留数量滚动清理旧备份。

    Args:
        db_path: 源数据库文件路径
        out_dir: 备份输出目录（不存在会自动创建）
        keep: 保留最近多少份备份，多余的从最旧开始删除

    Returns:
        新生成的备份文件路径

    Raises:
        BackupError: 源库不存在或备份写入失败
    """
    if not db_path.exists():
        raise BackupError(f"源数据库不存在: {db_path}")

    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = out_dir / f"{db_path.stem}_{stamp}.db"

    src = None
    dst = None
    try:
        src = sqlite3.connect(str(db_path))
        dst = sqlite3.connect(str(backup_path))
        with dst:
            src.backup(dst)
    except sqlite3.Error as e:
        # 备份失败时清掉可能写了一半的残档，避免污染备份目录
        if backup_path.exists():
            backup_path.unlink()
        raise BackupError(f"备份失败: {e}") from e
    finally:
        if src is not None:
            src.close()
        if dst is not None:
            dst.close()

    _rotate(out_dir, db_path.stem, keep)
    return backup_path


def _rotate(out_dir: Path, stem: str, keep: int) -> int:
    """只保留最近 keep 份备份，删除更旧的。返回删除数量。"""
    if keep <= 0:
        return 0
    backups = sorted(
        out_dir.glob(f"{stem}_*.db"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    removed = 0
    for old in backups[keep:]:
        old.unlink()
        removed += 1
    return removed


def main() -> int:
    parser = argparse.ArgumentParser(description="渥古灯饰数据库备份")
    parser.add_argument(
        "--db",
        default=str(PROJECT / "wogu_ledger.db"),
        help="源数据库路径（默认项目根目录 wogu_ledger.db）",
    )
    parser.add_argument(
        "--out-dir",
        default=str(PROJECT / "data" / "backups"),
        help="备份输出目录（默认 data/backups）",
    )
    parser.add_argument(
        "--keep",
        type=int,
        default=14,
        help="保留最近多少份备份（默认14）",
    )
    args = parser.parse_args()

    try:
        backup_path = backup_database(Path(args.db), Path(args.out_dir), args.keep)
    except BackupError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1

    size_kb = backup_path.stat().st_size / 1024
    print(f"✅ 备份完成: {backup_path}  ({size_kb:.1f} KB)")
    print(f"📦 保留最近 {args.keep} 份，多余的已自动清理。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
