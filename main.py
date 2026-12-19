import asyncio
import logging
import os
import re
import aiohttp
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

TOKEN = os.getenv("BOT_TOKEN")
WEBAPP_URL = "https://sozaevvv.github.io/UzParking/"

SB_URL = "https://bwxkqxtdsachrrenaqkt.supabase.co"
SB_KEY = os.getenv("SUPABASE_KEY") or "sb_publishable_oenZjsj98ZmMCTwS-dKr6A_gLVNQE0X"

LOTS = {
    "tcm": "Tashkent City Mall",
    "mgc": "Magic City Park",
    "alay": "Alay Bazaar",
    "chor": "Chorsu Bazaar",
    "tas": "Airport TAS",
}

bot = Bot(token=TOKEN)
dp = Dispatcher()


def norm_plate(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.upper())


async def sb_get(path: str) -> list[dict]:
    if not SB_KEY:
        return []
    headers = {
        "apikey": SB_KEY,
        "Authorization": f"Bearer {SB_KEY}",
    }
    timeout = aiohttp.ClientTimeout(total=10)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(f"{SB_URL}/rest/v1/{path}", headers=headers) as resp:
            if resp.status != 200:
                logging.warning("Supabase GET %s -> %s", path, resp.status)
                return []
            data = await resp.json()
            return data if isinstance(data, list) else []


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    text = (
        "Привет! 👋 Добро пожаловать в UzParking!\n\n"
        "Умный поиск, AI-прогноз загруженности и бронирование парковок в Ташкенте прямо в Telegram.\n\n"
        "Команды:\n"
        "• /spots [tcm|mgc|alay|chor|tas] — статусы мест\n"
        "• /booking 01 A 777 AA — поиск брони по номеру\n"
        "• /logs — последние проезды ANPR\n\n"
        "Жми кнопку ниже, чтобы открыть интерактивную карту! 🚀"
    )
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🚗 Открыть UzParking",
                    web_app=WebAppInfo(url=WEBAPP_URL),
                )
            ]
        ]
    )
    await message.answer(text, reply_markup=keyboard)


@dp.message(Command("spots"))
async def cmd_spots(message: types.Message):
    parts = (message.text or "").strip().split(maxsplit=1)
    lot_id = (parts[1] if len(parts) > 1 else "tcm").lower()

    rows = await sb_get(f"spots?select=bay_id,status&lot_id=eq.{lot_id}")
    if not rows:
        await message.answer(f"По парковке `{lot_id}` данных нет.", parse_mode="Markdown")
        return

    free = sum(1 for r in rows if r.get("status") == "f")
    booked = sum(1 for r in rows if r.get("status") == "b")
    occ = sum(1 for r in rows if r.get("status") == "o")
    name = LOTS.get(lot_id, lot_id)

    await message.answer(
        f"*{name}* (`{lot_id}`)\n"
        f"Свободно: *{free}* · Бронь: *{booked}* · Занято: *{occ}*",
        parse_mode="Markdown",
    )


@dp.message(Command("booking"))
async def cmd_booking(message: types.Message):
    parts = (message.text or "").strip().split(maxsplit=1)
    raw_plate = parts[1].strip() if len(parts) > 1 else ""
    target = norm_plate(raw_plate)
    if not target:
        await message.answer("Укажи номер: `/booking 01 A 777 AA`", parse_mode="Markdown")
        return

    rows = await sb_get("bookings?select=id,lot_id,bay_id,plate,model,status&limit=100")
    matches = [r for r in rows if norm_plate(r.get("plate", "")) == target]
    if not matches:
        await message.answer(f"Броней для `{raw_plate}` не найдено.", parse_mode="Markdown")
        return

    lines = [f"Брони для *{raw_plate}* ({len(matches)}):"]
    for m in matches[-5:]:
        lines.append(
            f"• `#{m.get('id')}` — {m.get('lot_id')} / *{m.get('bay_id')}* "
            f"({m.get('model') or '—'}, {m.get('status') or 'active'})"
        )
    await message.answer("\n".join(lines), parse_mode="Markdown")


@dp.message(Command("logs"))
async def cmd_logs(message: types.Message):
    rows = await sb_get("anpr_logs?select=lot_id,plate,decision,created_at&order=id.desc&limit=5")
    if not rows:
        await message.answer("Логов ANPR пока нет.")
        return

    lines = ["Последние проезды ANPR:"]
    for r in rows:
        lines.append(f"• `{r.get('plate')}` — *{r.get('decision')}* ({r.get('lot_id')})")
    await message.answer("\n".join(lines), parse_mode="Markdown")


async def main():
    if not TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN")
    print("Бот запущен и ждет команды /start...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
