import asyncio
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.filters import Command

import os

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID"))# ваш chat_id

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

@dp.message(Command("start"))
async def start(message: Message):
    await message.answer(
        "Привет! Напиши свой вопрос — он уйдёт анонимно."
    )

@dp.message(F.text)
async def forward_to_admin(message: Message):
    # Пересылаем админу
    await bot.send_message(
        ADMIN_ID,
        f"📩 Новый вопрос:\n\n{message.text}\n\n"
        f"От: @{message.from_user.username or 'скрыт'} (id: {message.from_user.id})"
    )
    await message.answer("✅ Вопрос отправлен!")

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
