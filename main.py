import os
import asyncio
import random
import json
import aiosqlite
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command

from continents import CONTINENTS

TOKEN = os.getenv("TOKEN")
if not TOKEN:
    raise SystemExit("ERROR: TOKEN environment variable not set")

bot = Bot(token=TOKEN)
dp = Dispatcher()

# =========================================
# ВЫБРАННЫЙ КОНТИНЕНТ ПОЛЬЗОВАТЕЛЯ
# =========================================
user_continents = {}

# =========================================
# UTIL
# =========================================

def normalize_text(text: str) -> str:
    return text.lower().replace("ё", "е")

# =========================================
# DB (НЕ ТРОГАЕМ)
# =========================================

async def init_db():
    async with aiosqlite.connect("bot.db") as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            user_id INTEGER,
            mode TEXT,
            remaining TEXT,
            correct INTEGER DEFAULT 0,
            wrong INTEGER DEFAULT 0,
            answers TEXT DEFAULT '[]'
        )
        """)
        await db.commit()

# =========================================
# KEYBOARDS
# =========================================

def continents_keyboard():
    return types.ReplyKeyboardMarkup(
        keyboard=[[types.KeyboardButton(text=name)] for name in CONTINENTS.keys()],
        resize_keyboard=True
    )

def main_keyboard():
    return types.ReplyKeyboardMarkup(
        keyboard=[
            [
                types.KeyboardButton(text="🏙 Столицы"),
                types.KeyboardButton(text="🚩 Флаги")
            ],
            [
                types.KeyboardButton(text="📜 Список стран")
            ]
        ],
        resize_keyboard=True
    )

# =========================================
# START
# =========================================

@dp.message(Command("start"))
async def start(msg: types.Message):
    await msg.answer(
        "🌍 Выбери континент:",
        reply_markup=continents_keyboard()
    )

# =========================================
# SELECT CONTINENT
# =========================================

@dp.message(F.text.in_(CONTINENTS.keys()))
async def select_continent(msg: types.Message):
    user_continents[msg.from_user.id] = msg.text
    await msg.answer(
        f"📍 Континент выбран: {msg.text}\n\nВыбери режим игры:",
        reply_markup=main_keyboard()
    )

# =========================================
# LIST COUNTRIES
# =========================================

@dp.message(F.text == "📜 Список стран")
async def show_country_list(msg: types.Message):
    continent = user_continents.get(msg.from_user.id)
    if not continent:
        await msg.answer("Сначала выбери континент.", reply_markup=continents_keyboard())
        return

    countries = CONTINENTS[continent]
    sorted_items = sorted(countries.items(), key=lambda x: x[0])

    text = f"📖 {continent}\n\n"
    for i, (country, (capital, flag)) in enumerate(sorted_items, start=1):
        text += f"{i}. {flag} {country} — {capital}\n"

    await msg.answer(text)

# =========================================
# START GAME
# =========================================

@dp.message(F.text.in_(["🏙 Столицы", "🚩 Флаги"]))
async def start_mode(msg: types.Message):
    continent = user_continents.get(msg.from_user.id)
    if not continent:
        await msg.answer("Сначала выбери континент.", reply_markup=continents_keyboard())
        return

    countries = CONTINENTS[continent]

    mode = "capitals" if "Столицы" in msg.text else "flags"
    all_keys = list(countries.keys())
    random.shuffle(all_keys)

    await save_session(msg.from_user.id, mode, all_keys)
    await ask_question(msg, mode, all_keys, countries)

# =========================================
# SESSION
# =========================================

async def save_session(user_id, mode, remaining):
    async with aiosqlite.connect("bot.db") as db:
        await db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        await db.execute("""
            INSERT INTO sessions (user_id, mode, remaining, answers)
            VALUES (?, ?, ?, ?)
        """, (user_id, mode, ",".join(remaining), json.dumps([])))
        await db.commit()

# =========================================
# QUESTIONS
# =========================================

async def ask_question(msg, mode, remaining, countries):
    if not remaining:
        await show_results(msg)
        return

    country = remaining[0]
    capital, flag = countries[country]

    if mode == "capitals":
        if random.choice([True, False]):
            question_type = "country_to_capital"
            await msg.answer(f"🌍 Какая столица у страны: {country}?")
        else:
            question_type = "capital_to_country"
            await msg.answer(f"🏙 Какая страна у столицы: {capital}?")
    else:
        question_type = "flag_to_country"
        await msg.answer(f"🚩 Что за страна с этим флагом: {flag}?")

    async with aiosqlite.connect("bot.db") as db:
        await db.execute(
            "UPDATE sessions SET mode=? WHERE user_id=?",
            (mode + ":" + question_type, msg.from_user.id)
        )
        await db.commit()

# =========================================
# ANSWERS
# =========================================

@dp.message(F.text & ~F.text.startswith("/"))
async def handle_answer(msg: types.Message):
    continent = user_continents.get(msg.from_user.id)
    if not continent:
        return

    countries = CONTINENTS[continent]

    async with aiosqlite.connect("bot.db") as db:
        cur = await db.execute(
            "SELECT mode, remaining, correct, wrong, answers FROM sessions WHERE user_id = ?",
            (msg.from_user.id,)
        )
        row = await cur.fetchone()

    if not row:
        return

    mode_full, remaining, correct, wrong, answers_json = row
    mode, question_type = mode_full.split(":")
    remaining = remaining.split(",")
    answers = json.loads(answers_json)

    country = remaining[0]
    capital, flag = countries[country]
    user_answer = msg.text.strip()
    is_correct = False

    if mode == "capitals":
        if question_type == "country_to_capital":
            is_correct = normalize_text(user_answer) == normalize_text(capital)
        elif question_type == "capital_to_country":
            is_correct = normalize_text(user_answer) == normalize_text(country)
    else:
        is_correct = normalize_text(user_answer) == normalize_text(country)

    answers.append({
        "country": country,
        "capital": capital,
        "flag": flag,
        "user": user_answer,
        "correct": is_correct
    })

    if is_correct:
        correct += 1
        await msg.answer("✅ Правильно!")
    else:
        wrong += 1
        await msg.answer(
            f"❌ Неверно! {flag} — {country}"
            if mode == "flags"
            else f"❌ Неверно! {country} — {capital}"
        )

    remaining.pop(0)

    async with aiosqlite.connect("bot.db") as db:
        await db.execute("""
            UPDATE sessions SET remaining=?, correct=?, wrong=?, answers=?
            WHERE user_id=?
        """, (",".join(remaining), correct, wrong, json.dumps(answers), msg.from_user.id))
        await db.commit()

    if remaining:
        await ask_question(msg, mode, remaining, countries)
    else:
        await show_results(msg)

# =========================================
# RESULTS
# =========================================

async def show_results(msg: types.Message):
    async with aiosqlite.connect("bot.db") as db:
        cur = await db.execute(
            "SELECT mode, correct, wrong, answers FROM sessions WHERE user_id = ?",
            (msg.from_user.id,)
        )
        row = await cur.fetchone()
        await db.execute("DELETE FROM sessions WHERE user_id = ?", (msg.from_user.id,))
        await db.commit()

    if not row:
        await msg.answer("Нет активной игры.", reply_markup=main_keyboard())
        return

    mode, correct, wrong, answers_json = row
    answers = json.loads(answers_json)

    result_lines = []
    for i, a in enumerate(answers, start=1):
        if mode == "flags":
            line = f"{i}. {a['flag']} - {a['country']}"
        else:
            line = f"{i}. {a['country']} — {a['capital']}"

        if a["correct"]:
            line += " ✅"
        else:
            line += f" ❌ (Вы ответили: {a['user']})"

        result_lines.append(line)

    await msg.answer(
        "🏁 Игра окончена!\n\n" + "\n".join(result_lines) + f"\n\n{correct}/{len(answers)}",
        reply_markup=main_keyboard()
    )

# =========================================
# RUN
# =========================================

async def main():
    await init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
