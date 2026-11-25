"""
Připomínka všem ověřeným uživatelům, ať si zkontrolují své příhozy (posílá se 25. a 26. 11.).

Bez parametrů jen vypíše, komu by se e-mail poslal (nic neodešle):
    python -m scripts.send_ending_reminder

Zkušební e-mail na jednu adresu:
    python -m scripts.send_ending_reminder --test-to nekdo@example.com

Ostré odeslání všem:
    python -m scripts.send_ending_reminder --send

Odeslané adresy se zapisují do --log souboru (výchozí je jeden soubor na den), opakované
spuštění téhož dne je přeskočí (když se rozesílání v půlce přeruší, stačí příkaz spustit znovu).
Další den se tak e-mail pošle všem znovu.
"""
import argparse
import asyncio
import logging
import sys
from datetime import date
from pathlib import Path

from fastapi_mail import FastMail, MessageSchema, MessageType

from config import get_settings
from database import SessionLocal
from models import User
from utils.email_actions import connection_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("ending_reminder")

SUBJECT = "Dobročinná aukce stále běží – zkontrolujte své příhozy!"


def build_body(first_name: str, my_bids_link: str) -> str:
    return f"""Milí dražitelé,

naše dobročinná aukce je v plném proudu! ❤️

Připomínáme, abyste si průběžně kontrolovali své dražené položky a ověřili, zda vás někdo nepřehodil.
Letos již nechodí automatická e-mailová upozornění na přehození vaší nabídky, jak tomu bylo v minulých letech.
Nenechte si proto své vyhlédnuté kousky utéct! 😊

Své příhozy a sledované aukce najdete zde:
{my_bids_link}

Aukce končí v pátek 27.11. ve 20:00.

Děkujeme, že dražíte a pomáháte dobré věci! ❤️
"""


def load_recipients() -> list[tuple[str, str]]:
    db = SessionLocal()
    try:
        rows = (
            db.query(User.email, User.first_name)
            .filter(User.is_verified.is_(True))
            .order_by(User.id)
            .all()
        )
        return [(email.strip(), (first_name or "").strip()) for email, first_name in rows if email]
    finally:
        db.close()


async def send_one(fm: FastMail, email: str, first_name: str, link: str) -> None:
    message = MessageSchema(
        subject=SUBJECT,
        recipients=[email],
        body=build_body(first_name, link),
        subtype=MessageType.plain,
    )
    await fm.send_message(message)


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--send", action="store_true", help="opravdu odeslat všem ověřeným uživatelům")
    mode.add_argument("--test-to", metavar="EMAIL", help="poslat jen jeden zkušební e-mail na tuto adresu")
    parser.add_argument("--log", default=f"/tmp/ending_reminder_sent_{date.today().isoformat()}.txt", help="soubor s adresami, které už dnes e-mail dostaly")
    parser.add_argument("--delay", type=float, default=1.0, help="pauza mezi e-maily v sekundách")
    args = parser.parse_args()

    link = f"{get_settings().FRONTEND_URL.rstrip('/')}/profil/moje-prihozy"
    fm = FastMail(connection_config)

    if args.test_to:
        await send_one(fm, args.test_to, "", link)
        logger.info("Zkušební e-mail odeslán na %s", args.test_to)
        return 0

    log_path = Path(args.log)
    already_sent = set(log_path.read_text().split()) if log_path.exists() else set()
    recipients = [(e, n) for e, n in load_recipients() if e not in already_sent]
    logger.info("Odkaz v e-mailu: %s", link)
    logger.info("Příjemců: %d (už dříve odesláno: %d)", len(recipients), len(already_sent))

    if not args.send:
        for email, _ in recipients:
            print(email)
        logger.info("Nic se neodeslalo. Pro ostré odeslání spusťte s --send.")
        return 0

    sent, failed = 0, 0
    with log_path.open("a") as log:
        for email, first_name in recipients:
            try:
                await send_one(fm, email, first_name, link)
                log.write(email + "\n")
                log.flush()
                sent += 1
            except Exception as e:
                failed += 1
                logger.error("Nepodařilo se odeslat na %s: %s", email, e)
            await asyncio.sleep(args.delay)

    logger.info("Hotovo: odesláno %d, chyb %d", sent, failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
