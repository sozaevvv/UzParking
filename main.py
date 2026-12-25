import asyncio
import logging
import os
import re
import aiohttp
from aiohttp import web

TOKEN = os.getenv("BOT_TOKEN")
WEBAPP_URL = os.getenv("WEBAPP_URL", "https://sozaevvv.github.io/UzParking/")
SB_URL = os.getenv("SUPABASE_URL", "https://bwxkqxtdsachrrenaqkt.supabase.co")
SB_KEY = os.getenv("SUPABASE_KEY") or "sb_publishable_oenZjsj98ZmMCTwS-dKr6A_gLVNQE0X"

LOTS = {
    "tcm": "Tashkent City Mall",
    "mgc": "Magic City Park",
    "alay": "Alay Bazaar",
    "chor": "Chorsu Bazaar",
    "tas": "Airport TAS",
}


def norm_plate(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.upper())


async def tg_call(session: aiohttp.ClientSession, method: str, payload: dict):
    url = f"https://api.telegram.org/bot{TOKEN}/{method}"
    async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=35)) as resp:
        return await resp.json()


async def sb_get(session: aiohttp.ClientSession, path: str) -> list[dict]:
    if not SB_KEY:
        return []
    headers = {"apikey": SB_KEY}
    if SB_KEY.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {SB_KEY}"
    async with session.get(f"{SB_URL}/rest/v1/{path}", headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as resp:
        if resp.status != 200:
            logging.warning("Supabase GET %s -> %s", path, resp.status)
            return []
        data = await resp.json()
        return data if isinstance(data, list) else []


async def handle_message(session: aiohttp.ClientSession, msg: dict):
    chat_id = msg["chat"]["id"]
    text = (msg.get("text") or "").strip()

    if text.startswith("/start"):
        body = (
            "Привет! 👋 Добро пожаловать в *UzParking*.\n\n"
            "• Нажми *Открыть UzParking*, чтобы выбрать место на карте.\n"
            "• Чтобы проверить свою бронь: `/booking 01 A 777 AA`"
        )
        keyboard = {
            "inline_keyboard": [
                [{"text": "🚗 Открыть UzParking", "web_app": {"url": WEBAPP_URL}}],
                [{"text": "📋 Мои брони", "callback_data": "my_bookings_hint"}],
            ]
        }
        await tg_call(session, "sendMessage", {
            "chat_id": chat_id,
            "text": body,
            "parse_mode": "Markdown",
            "reply_markup": keyboard,
        })
        return

    if text.startswith("/booking"):
        parts = text.split(maxsplit=1)
        raw_plate = parts[1].strip() if len(parts) > 1 else ""
        target = norm_plate(raw_plate)
        if not target:
            await tg_call(session, "sendMessage", {
                "chat_id": chat_id,
                "text": "Укажи номер авто: `/booking 01 A 777 AA`",
                "parse_mode": "Markdown",
            })
            return

        rows = await sb_get(session, "bookings?select=id,lot_id,bay_id,plate,model,status&limit=100")
        matches = [r for r in rows if norm_plate(r.get("plate", "")) == target and r.get("status") != "cancelled"]
        if not matches:
            await tg_call(session, "sendMessage", {
                "chat_id": chat_id,
                "text": f"Активных броней для `{raw_plate}` не найдено.",
                "parse_mode": "Markdown",
            })
            return

        lines = [f"🚗 *Ваши брони ({raw_plate}):*"]
        for m in matches[-5:]:
            lot_name = LOTS.get(m.get("lot_id", ""), m.get("lot_id", ""))
            lines.append(
                f"• *{lot_name}* — место *{m.get('bay_id')}* (`#{m.get('id')}`)\n"
                f"  Авто: {m.get('model') or '—'} · Статус: {m.get('status') or 'reserved'}"
            )
        await tg_call(session, "sendMessage", {
            "chat_id": chat_id,
            "text": "\n".join(lines),
            "parse_mode": "Markdown",
        })


async def handle_callback(session: aiohttp.ClientSession, cb: dict):
    cb_id = cb["id"]
    chat_id = cb["message"]["chat"]["id"]
    if cb.get("data") == "my_bookings_hint":
        await tg_call(session, "sendMessage", {
            "chat_id": chat_id,
            "text": "Отправь команду с номером авто: `/booking 01 A 777 AA`",
            "parse_mode": "Markdown",
        })
    await tg_call(session, "answerCallbackQuery", {"callback_query_id": cb_id})


async def health(request):
    return web.Response(text="UzParking bot is running")


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", "10000"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


async def poll_bot():
    offset = 0
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                data = await tg_call(session, "getUpdates", {"offset": offset, "timeout": 25})
                for upd in data.get("result", []):
                    offset = upd["update_id"] + 1
                    if "message" in upd:
                        await handle_message(session, upd["message"])
                    elif "callback_query" in upd:
                        await handle_callback(session, upd["callback_query"])
            except Exception as e:
                logging.warning("Polling error: %s", e)
                await asyncio.sleep(3)


async def main():
    if not TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN")
    await start_web_server()
    await poll_bot()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
