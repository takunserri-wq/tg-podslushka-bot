import asyncio
import os
import time
from collections import defaultdict

from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID"))

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# --- Антиспам: последний вопрос от юзера ---
last_question_time = defaultdict(float)
COOLDOWN = 5 * 60  # 5 минут в секундах

# --- Хранилище: какой вопрос кому отвечаем ---
# message_id_у_админа -> user_id_автора
reply_map = {}

# --- FSM для ответа ---
class ReplyState(StatesGroup):
    waiting_for_text = State()


@dp.message(Command("start"))
async def start(message: Message):
    await message.answer(
        "Привет! Чтобы задать вопрос, напиши /newquestion\n"
        "Можно прикрепить фото или видео."
    )


@dp.message(Command("newquestion"))
async def new_question(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Напиши свой вопрос (можно с фото или видео). Он уйдёт анонимно."
    )


# --- Обработка текста, фото, видео как вопроса ---
@dp.message(F.text | F.photo | F.video)
async def forward_to_admin(message: Message, state: FSMContext):
    # Если админ сейчас в режиме ответа — обрабатываем отдельно
    data = await state.get_data()
    if message.from_user.id == ADMIN_ID and data.get("replying_to"):
        target_user = data["replying_to"]
        try:
            await bot.send_message(
                target_user,
                f"💬 Ответ от администратора:\n\n{message.text or ''}"
            )
        except Exception:
            await message.answer("⚠️ Не удалось отправить ответ (пользователь заблокировал бота или удалил чат).")
            await state.clear()
            return

        # Также пересылаем медиа, если есть
        if message.photo:
            await bot.send_photo(target_user, message.photo[-1].file_id)
        if message.video:
            await bot.send_video(target_user, message.video.file_id)

        await message.answer("✅ Ответ отправлен пользователю.")
        await state.clear()
        return

    # --- Кулдаун для обычных пользователей ---
    user_id = message.from_user.id
    now = time.time()
    if user_id != ADMIN_ID and now - last_question_time[user_id] < COOLDOWN:
        left = int(COOLDOWN - (now - last_question_time[user_id]))
        minutes, seconds = divmod(left, 60)
        await message.answer(
            f"⏳ Подожди ещё {minutes} мин {seconds} сек перед следующим вопросом."
        )
        return

    last_question_time[user_id] = now

    # --- Пересылаем админу ---
    text_preview = message.text or message.caption or "(без текста)"
    header = (
        f"📩 Новый вопрос:\n\n{text_preview}\n\n"
        f"От: @{message.from_user.username or 'скрыт'} (id: {message.from_user.id})"
    )

    # Кнопка «Ответить»
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="✉️ Ответить автору",
                callback_data=f"reply:{user_id}"
            )]
        ]
    )

    try:
        if message.photo:
            sent = await bot.send_photo(
                ADMIN_ID,
                message.photo[-1].file_id,
                caption=header,
                reply_markup=keyboard
            )
        elif message.video:
            sent = await bot.send_video(
                ADMIN_ID,
                message.video.file_id,
                caption=header,
                reply_markup=keyboard
            )
        else:
            sent = await bot.send_message(
                ADMIN_ID,
                header,
                reply_markup=keyboard
            )
        reply_map[sent.message_id] = user_id
    except Exception as e:
        await message.answer("⚠️ Не удалось отправить вопрос. Попробуй позже.")
        return

    await message.answer("✅ Вопрос отправлен! Ответ придёт сюда же.")


# --- Обработка нажатия «Ответить» ---
@dp.callback_query(F.data.startswith("reply:"))
async def reply_callback(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Это только для админа.", show_alert=True)
        return

    user_id = int(callback.data.split(":")[1])
    await state.update_data(replying_to=user_id)
    await state.set_state(ReplyState.waiting_for_text)

    await callback.message.answer(
        "✍️ Напиши ответ (текст, фото или видео). /cancel — отменить."
    )
    await callback.answer()


@dp.message(Command("cancel"))
async def cancel_reply(message: Message, state: FSMContext):
    if message.from_user.id == ADMIN_ID:
        await state.clear()
        await message.answer("Отменено.")


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
