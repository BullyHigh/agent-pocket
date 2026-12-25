"""Manage browser access from a trusted local terminal."""

import argparse
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .store import connect, invite, manage


def timestamp(value):
    return datetime.fromtimestamp(value).isoformat(timespec="seconds") if value else "-"


def main():
    parser = argparse.ArgumentParser(description="管理 Agent Pocket 浏览器授权")
    parser.add_argument("directory", type=Path, help="与 --browser-auth 相同的授权目录")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("invite", help="生成有效期 15 分钟的一次性绑定码")
    commands.add_parser("status", help="查看授权状态及浏览器编号")
    commands.add_parser("cancel", help="取消未使用的绑定码")
    commands.add_parser("disable-all", help="停用所有浏览器并取消绑定码")
    for name, description in (
        ("disable", "临时停用"),
        ("enable", "重新启用"),
        ("revoke", "永久删除授权"),
    ):
        commands.add_parser(name, help=description).add_argument(
            "reference", help="浏览器编号"
        )
    args = parser.parse_args()
    with closing(connect(args.directory)) as db:
        if args.action == "invite":
            print(invite(db))
        elif args.action == "status":
            for key, disabled, created, seen in db.execute(
                "SELECT id,disabled,created,seen FROM devices ORDER BY created"
            ):
                print(
                    key[:16],
                    "停用" if disabled else "启用",
                    "创建",
                    timestamp(created),
                    "最近请求",
                    timestamp(seen),
                )
            pending = db.execute(
                "SELECT expire FROM invite WHERE expire>?", (time.time(),)
            ).fetchone()
            print("绑定码有效至", timestamp(pending[0]) if pending else "-")
        else:
            try:
                manage(db, args.action, getattr(args, "reference", None))
            except ValueError as exc:
                parser.error(str(exc))


if __name__ == "__main__":
    main()
