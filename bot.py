import os
import sqlite3
import logging
from typing import Optional

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.utils.keyboard import InlineKeyboardBuilder

TOKEN = os.getenv("BOT_TOKEN")
DB_PATH = os.getenv("DB_PATH", "wishlist.db")

if not TOKEN:
    raise RuntimeError("Set BOT_TOKEN environment variable before starting the bot.")

logging.basicConfig(level=logging.INFO)
bot = Bot(TOKEN)
dp = Dispatcher(storage=MemoryStorage())


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS wishes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                url TEXT,
                price TEXT,
                photo_id TEXT,
                reserved_by INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


class AddWish(StatesGroup):
    title = State()
    url = State()
    price = State()
    photo = State()


def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Добавить желание", callback_data="add")],
        [InlineKeyboardButton(text="🎁 Мой вишлист", callback_data="mine")],
        [InlineKeyboardButton(text="🔗 Ссылка на мой вишлист", callback_data="share")],
        [InlineKeyboardButton(text="ℹ️ Помощь", callback_data="help")]
    ])


async def get_bot_username():
    me = await bot.get_me()
    return me.username


@dp.message(CommandStart())
async def start(message: Message):
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1 and parts[1].startswith("wishlist_"):
        try:
            owner_id = int(parts[1].split("_", 1)[1])
        except ValueError:
            await message.answer("Не удалось открыть этот вишлист.")
            return
        await show_shared_list(message, owner_id)
        return

    await message.answer(
        "Привет! 🎀 Это твой личный Wishlist.\n\n"
        "Добавляй желания, делись списком с друзьями и получай подарки!",
        reply_markup=main_menu()
    )


async def show_shared_list(message: Message, owner_id: int):
    with db() as conn:
        owner = conn.execute(
            "SELECT id FROM wishes WHERE owner_id=? LIMIT 1", (owner_id,)
        ).fetchone()
        wishes = conn.execute(
            "SELECT * FROM wishes WHERE owner_id=? ORDER BY id DESC", (owner_id,)
        ).fetchall()

    if not wishes:
        await message.answer("Пока в этом вишлисте нет желаний.")
        return

    await message.answer("🎁 Вишлист пользователя:\nНажми «Забронировать», если хочешь подарить что-то из списка.")
    for wish in wishes:
        reserved = wish["reserved_by"] is not None
        text = f"🎁 <b>{wish['title']}</b>"
        if wish["price"]:
            text += f"\n💰 Цена: {wish['price']}"
        if wish["url"]:
            text += f"\n🔗 {wish['url']}"
        if reserved:
            text += "\n\n🔒 Уже забронировано"
            await message.answer(text, parse_mode="HTML")
        else:
            kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text="🎀 Забронировать",
                    callback_data=f"reserve:{wish['id']}:{owner_id}"
                )
            ]])
            if wish["photo_id"]:
                await message.answer_photo(wish["photo_id"], caption=text, reply_markup=kb, parse_mode="HTML")
            else:
                await message.answer(text, reply_markup=kb, parse_mode="HTML")


@dp.callback_query(F.data == "add")
async def add_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(AddWish.title)
    await callback.message.answer("Как называется желание? Напиши название подарка.")
    await callback.answer()


@dp.message(AddWish.title)
async def add_title(message: Message, state: FSMContext):
    await state.update_data(title=message.text.strip())
    await state.set_state(AddWish.url)
    await message.answer("Отправь ссылку на товар или напиши «нет».")


@dp.message(AddWish.url)
async def add_url(message: Message, state: FSMContext):
    value = (message.text or "").strip()
    await state.update_data(url=None if value.lower() in ("нет", "нету", "-") else value)
    await state.set_state(AddWish.price)
    await message.answer("Укажи примерную цену или напиши «нет».")


@dp.message(AddWish.price)
async def add_price(message: Message, state: FSMContext):
    value = (message.text or "").strip()
    await state.update_data(price=None if value.lower() in ("нет", "нету", "-") else value)
    await state.set_state(AddWish.photo)
    await message.answer("Пришли фотографию подарка или напиши «нет».")


@dp.message(AddWish.photo)
async def add_photo(message: Message, state: FSMContext):
    photo_id: Optional[str] = None
    if message.photo:
        photo_id = message.photo[-1].file_id
    elif (message.text or "").strip().lower() not in ("нет", "нету", "-"):
        await message.answer("Пожалуйста, пришли фото или напиши «нет».")
        return

    data = await state.get_data()
    with db() as conn:
        conn.execute(
            "INSERT INTO wishes(owner_id,title,url,price,photo_id) VALUES(?,?,?,?,?)",
            (message.from_user.id, data["title"], data.get("url"), data.get("price"), photo_id)
        )
    await state.clear()
    await message.answer("Готово! Желание добавлено в твой список 🎀", reply_markup=main_menu())


@dp.callback_query(F.data == "mine")
async def mine(callback: CallbackQuery):
    user_id = callback.from_user.id
    with db() as conn:
        wishes = conn.execute(
            "SELECT * FROM wishes WHERE owner_id=? ORDER BY id DESC", (user_id,)
        ).fetchall()

    if not wishes:
        await callback.message.answer("Твой список пока пуст. Нажми «Добавить желание» 🎁", reply_markup=main_menu())
    else:
        await callback.message.answer("💗 Твой Wishlist:")
        for wish in wishes:
            status = "🔒 Забронировано" if wish["reserved_by"] else "🟢 Свободно"
            text = f"🎁 <b>{wish['title']}</b>\n{status}"
            if wish["price"]:
                text += f"\n💰 {wish['price']}"
            if wish["url"]:
                text += f"\n🔗 {wish['url']}"
            kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="🗑 Удалить", callback_data=f"delete:{wish['id']}")
            ]])
            if wish["photo_id"]:
                await callback.message.answer_photo(wish["photo_id"], caption=text, reply_markup=kb, parse_mode="HTML")
            else:
                await callback.message.answer(text, reply_markup=kb, parse_mode="HTML")
    await callback.answer()


@dp.callback_query(F.data == "share")
async def share(callback: CallbackQuery):
    username = await get_bot_username()
    link = f"https://t.me/{username}?start=wishlist_{callback.from_user.id}"
    await callback.message.answer(
        "🔗 Твоя личная ссылка на вишлист:\n"
        f"{link}\n\nОтправь её друзьям!"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("reserve:"))
async def reserve(callback: CallbackQuery):
    _, wish_id, owner_id = callback.data.split(":")
    wish_id, owner_id = int(wish_id), int(owner_id)
    if callback.from_user.id == owner_id:
        await callback.answer("Нельзя бронировать собственное желание 😊", show_alert=True)
        return

    with db() as conn:
        wish = conn.execute(
            "SELECT * FROM wishes WHERE id=? AND owner_id=?", (wish_id, owner_id)
        ).fetchone()
        if not wish:
            await callback.answer("Это желание уже недоступно.", show_alert=True)
            return
        if wish["reserved_by"] is not None:
            await callback.answer("Кто-то уже забронировал этот подарок.", show_alert=True)
            return
        conn.execute("UPDATE wishes SET reserved_by=? WHERE id=? AND reserved_by IS NULL",
                     (callback.from_user.id, wish_id))
        updated = conn.execute("SELECT reserved_by FROM wishes WHERE id=?", (wish_id,)).fetchone()

    if updated["reserved_by"] != callback.from_user.id:
        await callback.answer("Подарок уже забронировали.", show_alert=True)
        return

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer("🎉 Подарок забронирован! Имя останется сюрпризом для владельца вишлиста.")
    await callback.answer("Забронировано!")


@dp.callback_query(F.data.startswith("delete:"))
async def delete_wish(callback: CallbackQuery):
    wish_id = int(callback.data.split(":")[1])
    with db() as conn:
        conn.execute("DELETE FROM wishes WHERE id=? AND owner_id=?",
                     (wish_id, callback.from_user.id))
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer("Желание удалено.")


@dp.callback_query(F.data == "help")
async def help_callback(callback: CallbackQuery):
    await callback.message.answer(
        "Как пользоваться:\n"
        "1. Добавь желание — название, ссылку, цену и фото.\n"
        "2. Открой «Ссылка на мой вишлист» и отправь её друзьям.\n"
        "3. Друзья смогут бронировать подарки.\n"
        "4. Бронь скрыта от владельца списка, чтобы сохранить сюрприз."
    )
    await callback.answer()


async def main():
    init_db()
    await dp.start_polling(bot)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
