import argparse
from getpass import getpass
import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import PASSWORDS, USERNAME
from .db import User, engine, initialize


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init-db", "create-admin"])
    parser.add_argument("username", nargs="?")
    args = parser.parse_args()
    initialize()
    if args.command == "init-db":
        return
    username = (args.username or "").lower()
    if not USERNAME.fullmatch(username):
        parser.error("Use a 3–64 character username (letters, numbers, dots, underscores or hyphens).")
    password = os.getenv("CHORDLAB_BOOTSTRAP_PASSWORD")
    if password is None:
        password = getpass("Administrator password: ")
        if password != getpass("Repeat password: "):
            parser.error("Passwords differ.")
    if not 12 <= len(password) <= 256:
        parser.error("Use a password of 12–256 characters.")
    with Session(engine) as db:
        if db.scalar(select(User.id).where(User.username == username)):
            parser.error("This username already exists.")
        db.add(User(username=username, password=PASSWORDS.hash(password), is_admin=True))
        db.commit()
    print(f"Created administrator {username}.")


if __name__ == "__main__":
    main()
