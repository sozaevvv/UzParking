import asyncio
import logging
import os
import re
import aiohttp
from aiogram import Bot, Dispatcher, F, types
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
    headers = {"apikey": SB_KEY}
    if SB_KEY.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {SB_KEY}"
    timeout = aiohttp.ClientTimeout(total=10)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(f"{SB_URL}/rest/v1/{path}", headers=headers) as resp:
            if resp.status != 200:
                logging.warning("Supabase GET %s -> %s", path, resp.status)
                return []
            data = await resp.json()
            return data if isinstance(data, list) else []


def user_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🚗 Открыть UzParking",
                    web_app=WebAppInfo(url=WEBAPP_URL),
                )
            ],
            [
                InlineKeyboardButton(
                    text="📋 Мои брони",
                    callback_data="my_bookings_hint",
                )
            ],
        ]
    )


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    text = (
        "Привет! 👋 Добро пожаловать в **UzParking**!\n\n"
        "Находи свободные места и бронируй парковку в Ташкенте в пару кликов.\n\n"
        "• Жми **«Открыть UzParking»**, чтобы выбрать место на карте.\n"
        "• Чтобы проверить свою бронь, отправь:\n"
        "`/booking 01 A 777 AA`"
    )
    await message.answer(text, reply_markup=user_keyboard(), parse_mode="Markdown")


@dp.callback_query(F.data == "my_bookings_hint")
async def cb_bookings_hint(callback: types.CallbackQuery):
    await callback.message.answer(
        "Отправь команду с номером авто, например:\n`/booking 01 A 777 AA`",
        parse_mode="Markdown",
    )
    await callback.answer()


@dp.message(Command("booking"))
async def cmd_booking(message: types.Message):
    parts = (message.text or "").strip().split(maxsplit=1)
    raw_plate = parts[1].strip() if len(parts) > 1 else ""
    target = norm_plate(raw_plate)
    if not target:
        await message.answer("Укажи номер авто:\n`/booking 01 A 777 AA`", parse_mode="Markdown")
        return

    rows = await sb_get("bookings?select=id,lot_id,bay_id,plate,model,status&limit=100")
    matches = [r for r in rows if norm_plate(r.get("plate", "")) == target]
    if not matches:
        await message.answer(f"Активных броней для `{raw_plate}` не найдено.", parse_mode="Markdown")
        return

    lines = [f"🚗 **Ваши брони ({raw_plate}):**"]
    for m in matches[-5:]:
        lot_name = LOTS.get(m.get("lot_id", ""), m.get("lot_id", ""))
        lines.append(
            f"• *{lot_name}* — место **{m.get('bay_id')}** (`#{m.get('id')}`)\n"
            f"  Авто: {m.get('model') or '—'} · Статус: {m.get('status') or 'reserved'}"
        )
    await message.answer("\n".join(lines), parse_mode="Markdown")


async def main():
    if not TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN")
    print("Пользовательский бот UzParking запущен...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
