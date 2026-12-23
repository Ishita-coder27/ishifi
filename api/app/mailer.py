"""Development verification links only. Production requires a mail adapter."""
from . import config


def send_mail(to: str, subject: str, link: str) -> str | None:
    return link if config.IS_DEV else None
