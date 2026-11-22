"""Small admin CLI.

uv run python -m app.cli make-admin you@example.com
uv run python -m app.cli grant you@example.com 100
"""

import argparse
import asyncio

from sqlalchemy import select

from app.db import get_sessionmaker
from app.models import CreditReason, User
from app.services import credits


async def _get_user(session, email: str) -> User:  # type: ignore[no-untyped-def]
    user = await session.scalar(select(User).where(User.email == email.lower()))
    if user is None:
        raise SystemExit(f"no user with email {email}")
    return user


async def make_admin(email: str) -> None:
    async with get_sessionmaker()() as session:
        user = await _get_user(session, email)
        user.is_admin = True
        await session.commit()
        print(f"{user.email} is now an admin")


async def grant(email: str, amount: int) -> None:
    async with get_sessionmaker()() as session:
        user = await _get_user(session, email)
        balance = await credits.grant(session, user.id, amount, CreditReason.ADMIN_GRANT, note="granted via CLI")
        await session.commit()
        print(f"{user.email} balance: {balance}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("make-admin")
    p.add_argument("email")
    p = sub.add_parser("grant")
    p.add_argument("email")
    p.add_argument("amount", type=int)
    args = parser.parse_args()
    if args.cmd == "make-admin":
        asyncio.run(make_admin(args.email))
    else:
        asyncio.run(grant(args.email, args.amount))


if __name__ == "__main__":
    main()
