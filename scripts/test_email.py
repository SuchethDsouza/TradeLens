"""Check your SMTP settings:  python -m scripts.test_email you@example.com

Sends a real test message with the same code path as the password-reset email and prints the exact reason if it fails.
"""
import sys
from email.message import EmailMessage
from email.utils import formataddr

from app.config import settings
from app.services.auth_service import smtp_deliver


def main() -> int:
    if len(sys.argv) != 2 or "@" not in sys.argv[1]:
        print("Usage: python -m scripts.test_email you@example.com")
        return 2
    if not settings.SMTP_HOST:
        print("SMTP_HOST is empty in .env — set SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD and EMAIL_FROM first.")
        return 1
    print(f"Server {settings.SMTP_HOST}:{settings.SMTP_PORT}  user={settings.SMTP_USERNAME or '(none)'}  from={settings.EMAIL_FROM}")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = "TradeLens test email", formataddr(("TradeLens", settings.EMAIL_FROM)), sys.argv[1]
    msg.set_content("If you can read this, TradeLens can send password-reset emails.")
    try:
        smtp_deliver(msg)
    except Exception as e:
        print(f"FAILED: {e.__class__.__name__}: {e}")
        print("Common causes: wrong app password (Gmail needs a 16-character App Password), wrong port (use 587, or 465 for SSL),")
        print("a blocked network, or EMAIL_FROM not matching the authenticated account.")
        return 1
    print("OK — message accepted by the server. Check the inbox (and spam folder).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
