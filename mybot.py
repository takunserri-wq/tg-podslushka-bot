import asyncio
import os
import time
from collections import defaultdict

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    InputMediaPhoto, InputMediaVideo, ReplyParameters
)
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

BOT_TOKEN = os.getenv("BOT_TOKEN")

# Список админов через запятую в переменной ADMIN_ID
# Например: 123456789,987654321
ADMIN_IDS = [
    int(x.strip())
    for x in os.getenv("ADMIN_ID", "").split(",")
    if x.strip()
]

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# --- Антиспам ---
last_question_time = defaultdict(float)
COOLDOWN = 5 * 60

# --- Хранилище ---
reply_map = {}

# --- Буфер для альбомов ---
media_groups = defaultdict(list)
media_group_tasks = {}


class ReplyState(StatesGroup):
    waiting_for_text = State()


@dp.message(Command("start"))
async def start(message: Message):
    await message.answer(
        "Привет! Чтобы задать вопрос, напиши /newquestion\n"
        "Можно прикрепить фото или видео (несколько тоже)."
    )


@dp.message(Command("newquestion"))
async def new_question(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Напиши свой вопрос (можно с фото или видео). Он уйдёт анонимно."
    )


@dp.message(Command("cancel"))
async def cancel_reply(message: Message, state: FSMContext):
    if message.from_user.id in ADMIN_IDS:
        await state.clear()
        await message.answer("Отменено.")


@dp.message(F.photo | F.video | F.text)
async def forward_to_admin(message: Message, state: FSMContext):
    data = await state.get_data()

    # Если админ отвечает
    if message.from_user.id in ADMIN_IDS and data.get("replying_to"):
        target_user = data["replying_to"]
        try:
            await bot.send_message(
                target_user,
                f"💬 Ответ от администратора:\n\n{message.text or ''}"
            )
        except Exception:
            await message.answer("⚠️ Не удалось отправить ответ (пользователь заблокировал бота).")
            await state.clear()
            return

        if message.photo:
            await bot.send_photo(target_user, message.photo[-1].file_id)
        if message.video:
            await bot.send_video(target_user, message.video.file_id)

        await message.answer("✅ Ответ отправлен пользователю.")
        await state.clear()
        return

    if message.media_group_id:
        group_key = (message.chat.id, message.media_group_id)
        media_groups[group_key].append(message)
        pending_task = media_group_tasks.get(group_key)
        if pending_task is not None:
            pending_task.cancel()
        media_group_tasks[group_key] = asyncio.create_task(process_media_group(group_key))
        return

    if await allow_question(message):
        await send_question_to_admin(message, message.from_user.id)


async def allow_question(message: Message) -> bool:
    user_id = message.from_user.id
    now = time.time()
    if user_id not in ADMIN_IDS and now - last_question_time[user_id] < COOLDOWN:
        left = int(COOLDOWN - (now - last_question_time[user_id]))
        minutes, seconds = divmod(left, 60)
        await message.answer(f"⏳ Подожди ещё {minutes} мин {seconds} сек.")
        return False

    last_question_time[user_id] = now
    return True


async def process_media_group(group_key):
    # Даём Telegram время прислать остальные элементы альбома.
    await asyncio.sleep(1.5)
    messages = media_groups.pop(group_key)
    media_group_tasks.pop(group_key)

    messages.sort(key=lambda m: m.message_id)
    first_message = messages[0]
    user = first_message.from_user
    if not await allow_question(first_message):
        return
    if len(messages) == 1:
        await send_question_to_admin(first_message, user.id)
        return

    caption = next((m.caption for m in messages if m.caption), "(без текста)")
    header = (
        f"📩 Новый вопрос (альбом из {len(messages)} шт.):\n\n{caption}\n\n"
        f"От: @{user.username or 'скрыт'} (id: {user.id})"
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="✉️ Ответить автору",
                callback_data=f"reply:{user.id}"
            )]
        ]
    )

    media = []
    for m in messages:
        if m.photo:
            media.append(InputMediaPhoto(media=m.photo[-1].file_id))
        elif m.video:
            media.append(InputMediaVideo(media=m.video.file_id))

    delivered = False
    for admin_id in ADMIN_IDS:
        try:
            sent = await bot.send_media_group(admin_id, media)
            await bot.send_message(
                admin_id, header, reply_markup=keyboard,
                reply_parameters=ReplyParameters(message_id=sent[0].message_id),
            )
            delivered = True
        except TelegramAPIError:
            continue

    if delivered:
        await first_message.answer("✅ Вопрос отправлен! Ответ придёт сюда же.")
    else:
        await first_message.answer("⚠️ Не удалось отправить вопрос администратору.")


async def send_question_to_admin(message: Message, user_id: int):
    text_preview = message.text or message.caption or "(без текста)"
    header = (
        f"📩 Новый вопрос:\n\n{text_preview}\n\n"
        f"От: @{message.from_user.username or 'скрыт'} (id: {message.from_user.id})"
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="✉️ Ответить автору",
                callback_data=f"reply:{user_id}"
            )]
        ]
    )

    for admin_id in ADMIN_IDS:
        try:
            if message.photo:
                sent = await bot.send_photo(
                    admin_id, message.photo[-1].file_id,
                    caption=header, reply_markup=keyboard
                )
            elif message.video:
                sent = await bot.send_video(
                    admin_id, message.video.file_id,
                    caption=header, reply_markup=keyboard
                )
            else:
                sent = await bot.send_message(admin_id, header, reply_markup=keyboard)
            reply_map[sent.message_id] = user_id
        except Exception:
            pass

    await message.answer("✅ Вопрос отправлен! Ответ придёт сюда же.")


@dp.callback_query(F.data.startswith("reply:"))
async def reply_callback(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Это только для админа.", show_alert=True)
        return

    user_id = int(callback.data.split(":")[1])
    await state.update_data(replying_to=user_id)
    await state.set_state(ReplyState.waiting_for_text)

    await callback.message.answer(
        "✍️ Напиши ответ (текст, фото или видео). /cancel — отменить."
    )
    await callback.answer()


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

