"""Create (or promote to) an administrator. The password is prompted, never taken from argv.

    python -m scripts.create_admin admin@example.com
"""
import getpass
import sys

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal, init_db
from app.models.tables import User, UserProfile
from app.security import hash_password
from app.services.trading_engine import ensure_accounts


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: python -m scripts.create_admin <email>")
    try:
        email = validate_email(sys.argv[1], check_deliverability=False).normalized.lower()
    except EmailNotValidError as e:
        sys.exit(f"Invalid email: {e}")
    pw = getpass.getpass("Password: ")
    if len(pw) < settings.MIN_PASSWORD_LENGTH or pw.isdigit() or pw.isalpha():
        sys.exit(f"Password must be at least {settings.MIN_PASSWORD_LENGTH} characters and mix letters with numbers/symbols.")
    if pw != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    init_db()
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == email))
        if u:
            u.role, u.password_hash, u.is_active, u.must_change_password = "admin", hash_password(pw), True, True
            print(f"Existing user {email} promoted to admin.")
        else:
            u = User(email=email, full_name="Administrator", password_hash=hash_password(pw), role="admin", must_change_password=True)
            u.profile = UserProfile(onboarding_completed=True)
            db.add(u)
            db.flush()
            ensure_accounts(db, u.id)
            print(f"Admin {email} created.")
        db.commit()
    print("The account must change its password at first login.")


if __name__ == "__main__":
    main()
