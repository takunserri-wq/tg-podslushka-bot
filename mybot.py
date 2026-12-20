import asyncio
import os
import time
from collections import defaultdict

from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    InputMediaPhoto, InputMediaVideo
)
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

BOT_TOKEN = os.getenv("BOT_TOKEN")

# Список админов через запятую: "123456789,987654321"
ADMIN_IDS = [
    int(x.strip())
    for x in os.getenv("ADMIN_ID", "").split(",")
    if x.strip()
]

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

last_question_time = defaultdict(float)
COOLDOWN = 5 * 60

reply_map = {}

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

    # --- Админ отвечает ---
    if message.from_user.id in ADMIN_IDS and data.get("replying_to"):
        target_user = data["replying_to"]
        try:
            await bot.send_message(
                target_user,
                f"💬 Ответ от администратора:\n\n{message.text or ''}"
            )
        except Exception as e:
            print(f"Ошибка отправки ответа пользователю {target_user}: {e}")
            await message.answer("⚠️ Не удалось отправить ответ.")
            await state.clear()
            return

        if message.photo:
            await bot.send_photo(target_user, message.photo[-1].file_id)
        if message.video:
            await bot.send_video(target_user, message.video.file_id)

        await message.answer("✅ Ответ отправлен пользователю.")
        await state.clear()
        return

    # --- Кулдаун ---
    user_id = message.from_user.id
    now = time.time()
    if user_id not in ADMIN_IDS and now - last_question_time[user_id] < COOLDOWN:
        left = int(COOLDOWN - (now - last_question_time[user_id]))
        minutes, seconds = divmod(left, 60)
        await message.answer(f"⏳ Подожди ещё {minutes} мин {seconds} сек.")
        return

    last_question_time[user_id] = now

    # --- Альбом ---
    if message.media_group_id:
        media_groups[message.media_group_id].append(message)
        if message.media_group_id not in media_group_tasks:
            media_group_tasks[message.media_group_id] = asyncio.create_task(
                process_media_group(message.media_group_id, message.from_user)
            )
        return

    # --- Обычное сообщение ---
    await send_question_to_admin(message, user_id)


async def process_media_group(group_id, user):
    await asyncio.sleep(1.5)
    messages = media_groups.pop(group_id, [])
    media_group_tasks.pop(group_id, None)

    if not messages:
        return

    messages.sort(key=lambda m: m.message_id)

    caption = messages[0].caption or "(без текста)"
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

    photos = [m for m in messages if m.photo]
    videos = [m for m in messages if m.video]

    for admin_id in ADMIN_IDS:
        try:
            if photos:
                media = [InputMediaPhoto(media=m.photo[-1].file_id) for m in photos]
                media[0].caption = header
                media[0].reply_markup = keyboard
                await bot.send_media_group(admin_id, media)
            elif videos:
                media = [InputMediaVideo(media=m.video.file_id) for m in videos]
                media[0].caption = header
                media[0].reply_markup = keyboard
                await bot.send_media_group(admin_id, media)
            else:
                await bot.send_message(admin_id, header, reply_markup=keyboard)
        except Exception as e:
            print(f"Ошибка отправки альбома админу {admin_id}: {e}")
            try:
                await bot.send_message(admin_id, header, reply_markup=keyboard)
                first = messages[0]
                if first.photo:
                    await bot.send_photo(admin_id, first.photo[-1].file_id)
                elif first.video:
                    await bot.send_video(admin_id, first.video.file_id)
            except Exception as e2:
                print(f"Fallback тоже не сработал для {admin_id}: {e2}")

    await bot.send_message(user.id, "✅ Вопрос отправлен! Ответ придёт сюда же.")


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
        except Exception as e:
            print(f"Ошибка отправки вопроса админу {admin_id}: {e}")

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
