import asyncio
import logging
import sqlite3
import json
import os
from datetime import datetime
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove, BotCommand
from openai import AsyncOpenAI

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
AI_MODEL = os.getenv("AI_MODEL")
DATABASE_PATH = os.getenv("DATABASE_PATH", "data/bot.db")

logging.basicConfig(level=logging.INFO)

# Initialize OpenRouter Client
client = AsyncOpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=OPENROUTER_API_KEY,
)

# Initialize Database
def init_db():
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            telegram_id INTEGER PRIMARY KEY,
            age INTEGER,
            height REAL,
            weight REAL,
            sex TEXT,
            activity REAL,
            goal INTEGER
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS food_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            product TEXT,
            calories REAL,
            protein REAL,
            fat REAL,
            carbs REAL,
            created_at TIMESTAMP DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (user_id) REFERENCES users (telegram_id)
        )
    ''')
    conn.commit()
    conn.close()

# Define FSM
class ProfileForm(StatesGroup):
    age = State()
    height = State()
    weight = State()
    sex = State()
    activity = State()

dp = Dispatcher()
bot = Bot(token=BOT_TOKEN)

def get_db_connection():
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    return conn

@dp.message(CommandStart())
async def cmd_start(message: types.Message, state: FSMContext):
    conn = get_db_connection()
    user = conn.execute("SELECT * FROM users WHERE telegram_id = ?", (message.from_user.id,)).fetchone()
    conn.close()

    if user:
        await message.answer("🍉 С возвращением! Профиль уже настроен. Вы можете сразу отправлять мне, что вы съели (например: \"Два яйца и авокадо тост\").")
    else:
        await message.answer("👋 Привет! Я твой умный трекер калорий. \nДля начала давай рассчитаем твою норму калорий.\n\nСколько тебе лет? (введите число)")
        await state.set_state(ProfileForm.age)

@dp.message(ProfileForm.age)
async def process_age(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        return await message.answer("Пожалуйста, введите корректный возраст (число).")
    await state.update_data(age=int(message.text))
    await message.answer("📏 Отлично! Какой у вас рост (в сантиметрах)?")
    await state.set_state(ProfileForm.height)

@dp.message(ProfileForm.height)
async def process_height(message: types.Message, state: FSMContext):
    try:
        height = float(message.text.replace(',', '.'))
    except ValueError:
        return await message.answer("Пожалуйста, введите корректный рост (число).")
    await state.update_data(height=height)
    await message.answer("⚖️ А какой у вас вес (в килограммах)?")
    await state.set_state(ProfileForm.weight)

@dp.message(ProfileForm.weight)
async def process_weight(message: types.Message, state: FSMContext):
    try:
        weight = float(message.text.replace(',', '.'))
    except ValueError:
        return await message.answer("Пожалуйста, введите корректный вес (число).")
    await state.update_data(weight=weight)
    
    markup = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="👨 Мужской"), KeyboardButton(text="👩 Женский")]],
        resize_keyboard=True,
        one_time_keyboard=True
    )
    await message.answer("⚧ Укажите ваш пол:", reply_markup=markup)
    await state.set_state(ProfileForm.sex)

@dp.message(ProfileForm.sex)
async def process_sex(message: types.Message, state: FSMContext):
    if message.text not in ["👨 Мужской", "👩 Женский"]:
        return await message.answer("Пожалуйста, выберите пол, используя кнопки ниже.")
    sex = 'male' if message.text == "👨 Мужской" else 'female'
    await state.update_data(sex=sex)
    
    markup = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Минимум (сидячая работа)")],
            [KeyboardButton(text="Слабая (1-3 тренировки/нед)")],
            [KeyboardButton(text="Средняя (3-5 тренировки/нед)")],
            [KeyboardButton(text="Высокая (каждый день)")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )
    await message.answer("🏃‍♂️ Какой у вас уровень активности?", reply_markup=markup)
    await state.set_state(ProfileForm.activity)

@dp.message(ProfileForm.activity)
async def process_activity(message: types.Message, state: FSMContext):
    activity_map = {
        "Минимум (сидячая работа)": 1.2,
        "Слабая (1-3 тренировки/нед)": 1.375,
        "Средняя (3-5 тренировки/нед)": 1.55,
        "Высокая (каждый день)": 1.725
    }
    if message.text not in activity_map:
        return await message.answer("Пожалуйста, выберите активность из предложенных вариантов.")
    
    data = await state.get_data()
    age = data['age']
    height = data['height']
    weight = data['weight']
    sex = data['sex']
    activity = activity_map[message.text]

    # ИМТ (BMI)
    bmi = weight / ((height / 100) ** 2)
    if bmi < 18.5:
        bmi_status = "Недостаточный вес"
    elif 18.5 <= bmi < 24.9:
        bmi_status = "Норма"
    elif 25 <= bmi < 29.9:
        bmi_status = "Избыточный вес"
    else:
        bmi_status = "Ожирение"

    # Норма BMR (Mifflin-St Jeor)
    if sex == 'male':
        bmr = 10 * weight + 6.25 * height - 5 * age + 5
    else:
        bmr = 10 * weight + 6.25 * height - 5 * age - 161
    
    daily_calories = int(bmr * activity)

    conn = get_db_connection()
    conn.execute('''
        INSERT OR REPLACE INTO users (telegram_id, age, height, weight, sex, activity, goal)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (message.from_user.id, age, height, weight, sex, activity, daily_calories))
    conn.commit()
    conn.close()

    await message.answer(
        f"✅ Профиль успешно настроен!\n\n"
        f"📊 Ваш ИМТ (BMI): <b>{bmi:.1f} кг/м²</b> ({bmi_status})\n"
        f"🎯 Ваша суточная норма: <b>{daily_calories} ккал</b>\n\n"
        f"🍽 Теперь вы можете просто написать мне, что вы съели, и я посчитаю КБЖУ "
        f"(например: «Съел омлет из двух яиц и кусок хлеба»).",
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="HTML"
    )
    await state.clear()


@dp.message(Command("goal"))
async def cmd_goal(message: types.Message):
    parts = message.text.split()
    conn = get_db_connection()
    if len(parts) > 1:
        if parts[1].isdigit():
            new_goal = int(parts[1])
            conn.execute("UPDATE users SET goal = ? WHERE telegram_id = ?", (new_goal, message.from_user.id))
            conn.commit()
            await message.answer(f"🎯 Ваша новая цель установлена: <b>{new_goal} ккал</b>", parse_mode="HTML")
        else:
            await message.answer("❌ Цель должна быть числом. Пример: `/goal 2000`", parse_mode="Markdown")
    else:
        user = conn.execute("SELECT goal FROM users WHERE telegram_id = ?", (message.from_user.id,)).fetchone()
        if user:
            await message.answer(
                f"🎯 Ваша текущая цель: <b>{user['goal']} ккал</b>\n\n"
                f"Чтобы установить новую цель, введите команду вручную вместе с числом.\n"
                f"Пример: <code>/goal 2200</code>", 
                parse_mode="HTML"
            )
        else:
            await message.answer("🤷‍♂️ Профиль не найден. Пожалуйста, напишите /start.")
    conn.close()


@dp.message(Command("reset", "reset_week", "reset_year"))
async def cmd_reset(message: types.Message):
    text = message.text.replace('_', ' ')
    parts = text.split()
    period = "today"
    if len(parts) > 1 and parts[1] in ["week", "year"]:
        period = parts[1]
    
    conn = get_db_connection()
    
    if period == "today":
        conn.execute("DELETE FROM food_logs WHERE user_id = ? AND date(created_at) = date('now', 'localtime')", (message.from_user.id,))
        msg = "🧹 Все записи за <b>сегодня</b> удалены."
    elif period == "week":
        conn.execute("DELETE FROM food_logs WHERE user_id = ? AND date(created_at) >= date('now', '-7 days', 'localtime')", (message.from_user.id,))
        msg = "🧹 Все записи за <b>последние 7 дней</b> удалены."
    elif period == "year":
        conn.execute("DELETE FROM food_logs WHERE user_id = ? AND date(created_at) >= date('now', '-1 year', 'localtime')", (message.from_user.id,))
        msg = "🧹 Все записи за <b>последний год</b> удалены."
        
    conn.commit()
    conn.close()
    await message.answer(msg, parse_mode="HTML")


@dp.message(Command("delete"))
async def cmd_delete(message: types.Message):
    conn = get_db_connection()
    last_log = conn.execute("SELECT id, product FROM food_logs WHERE user_id = ? ORDER BY created_at DESC LIMIT 1", (message.from_user.id,)).fetchone()
    if last_log:
        conn.execute("DELETE FROM food_logs WHERE id = ?", (last_log['id'],))
        conn.commit()
        await message.answer(f"🗑 Запись «<b>{last_log['product']}</b>» удалена.", parse_mode="HTML")
    else:
        await message.answer("📭 У вас нет записей для удаления.")
    conn.close()


@dp.message(Command("history"))
async def cmd_history(message: types.Message):
    conn = get_db_connection()
    logs = conn.execute("SELECT product, calories, created_at FROM food_logs WHERE user_id = ? ORDER BY created_at DESC LIMIT 10", (message.from_user.id,)).fetchall()
    conn.close()

    if logs:
        text = "📜 <b>Ваши последние 10 записей:</b>\n\n"
        for idx, log in enumerate(logs, 1):
            dt_obj = datetime.strptime(log['created_at'], "%Y-%m-%d %H:%M:%S")
            time_str = dt_obj.strftime("%d.%m %H:%M")
            text += f"{idx}. {log['product']} — <b>{log['calories']} ккал</b> ({time_str})\n"
        await message.answer(text, parse_mode="HTML")
    else:
        await message.answer("📭 У вас еще нет истории приема пищи.")


@dp.message(Command("stats", "stats_week", "stats_year"))
async def cmd_stats(message: types.Message):
    text = message.text.replace('_', ' ')
    parts = text.split()
    period = "today"
    if len(parts) > 1 and parts[1] in ["week", "year"]:
        period = parts[1]

    conn = get_db_connection()
    user = conn.execute("SELECT goal FROM users WHERE telegram_id = ?", (message.from_user.id,)).fetchone()
    
    if period == "today":
        data = conn.execute('''
            SELECT SUM(calories) as cal, SUM(protein) as p, SUM(fat) as f, SUM(carbs) as c 
            FROM food_logs 
            WHERE user_id = ? AND date(created_at) = date('now', 'localtime')
        ''', (message.from_user.id,)).fetchone()
        title = "📊 <b>Статистика за сегодня:</b>"
    elif period == "week":
        data = conn.execute('''
            SELECT SUM(calories) as cal, SUM(protein) as p, SUM(fat) as f, SUM(carbs) as c 
            FROM food_logs 
            WHERE user_id = ? AND date(created_at) >= date('now', '-7 days', 'localtime')
        ''', (message.from_user.id,)).fetchone()
        title = "📊 <b>Статистика за 7 дней:</b>"
    elif period == "year":
        data = conn.execute('''
            SELECT SUM(calories) as cal, SUM(protein) as p, SUM(fat) as f, SUM(carbs) as c 
            FROM food_logs 
            WHERE user_id = ? AND date(created_at) >= date('now', '-1 year', 'localtime')
        ''', (message.from_user.id,)).fetchone()
        title = "📊 <b>Статистика за год:</b>"
    
    conn.close()

    cal = data['cal'] or 0
    p = data['p'] or 0
    f = data['f'] or 0
    c = data['c'] or 0

    text = f"{title}\n\n"
    text += f"🔥 Калории: <b>{cal:.1f} ккал</b>\n"
    text += f"🥩 Белки: <b>{p:.1f} г</b>\n"
    text += f"🥑 Жиры: <b>{f:.1f} г</b>\n"
    text += f"🍞 Углеводы: <b>{c:.1f} г</b>\n"

    if period == "today" and user:
        goal = user['goal']
        text += f"\n🎯 Цель на сегодня: <b>{goal} ккал</b>\n"
        if cal > goal:
            text += f"❗ Вы превысили норму на <b>{cal - goal:.1f} ккал</b>."
        else:
            text += f"✅ Осталось до цели: <b>{goal - cal:.1f} ккал</b>."

    await message.answer(text, parse_mode="HTML")


@dp.message(F.text & ~F.text.startswith('/'))
async def process_food_text(message: types.Message):
    conn = get_db_connection()
    user = conn.execute("SELECT * FROM users WHERE telegram_id = ?", (message.from_user.id,)).fetchone()
    if not user:
        conn.close()
        return await message.answer("Сначала необходимо настроить профиль! Введите /start")

    await message.answer("🔄 Анализирую вашу еду. Секундочку...")

    prompt = f"""
    Проанализируй следующий текст с описанием еды и верни ТОЛЬКО валидный JSON с 5 полями:
    - "product": Улучшенное, понятное название блюда на русском
    - "calories": число ккал (только число)
    - "protein": белки в граммах (только число)
    - "fat": жиры в граммах (только число)
    - "carbs": углеводы в граммах (только число)
    
    Никакого дополнительного текста, markdown-блоков с кодом, только 100% чистый JSON. Если еда не определена, верни нули.
    Текст пользователя: {message.text}
    """

    try:
        response = await client.chat.completions.create(
            model=AI_MODEL,
            messages=[{"role": "user", "content": prompt}],
        )
        
        result_text = response.choices[0].message.content.strip()
        print(result_text)
        if result_text.startswith("```json"):
            result_text = result_text[7:-3].strip()
        elif result_text.startswith("```"):
            result_text = result_text[3:-3].strip()

        food_data = json.loads(result_text)

        product_name = food_data.get("product", "Неизвестная еда")
        cal = float(food_data.get("calories", 0))
        prot = float(food_data.get("protein", 0))
        fat = float(food_data.get("fat", 0))
        carbs = float(food_data.get("carbs", 0))

        conn.execute('''
            INSERT INTO food_logs (user_id, product, calories, protein, fat, carbs)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (message.from_user.id, product_name, cal, prot, fat, carbs))
        conn.commit()

        # Получаем данные за сегодня для расчета остатка
        today_cal_row = conn.execute('''
            SELECT SUM(calories) 
            FROM food_logs 
            WHERE user_id = ? AND date(created_at) = date('now', 'localtime')
        ''', (message.from_user.id,)).fetchone()
        
        today_cal = today_cal_row[0] if today_cal_row and today_cal_row[0] else 0
        goal = user['goal']

        reply_text = (
            f"✅ Записано: <b>{product_name}</b>\n\n"
            f"🔥 Калории: {cal} ккал\n"
            f"🥩 Б: {prot} г | 🥑 Ж: {fat} г | 🍞 У: {carbs} г\n\n"
            f"📊 Всего за сегодня: <b>{today_cal:.1f} / {goal} ккал</b>"
        )
        await message.answer(reply_text, parse_mode="HTML")

    except json.JSONDecodeError:
        logging.error(f"Failed to parse JSON: {result_text}")
        await message.answer("❌ Ошибка при разборе ответа от нейросети. Попробуйте описать еду чуть понятнее.")
    except Exception as e:
        logging.error(f"Error calling LLM: {e}")
        await message.answer("❌ Произошла ошибка при обращении к нейросети. Попробуйте позже.")
    finally:
        conn.close()

async def set_default_commands(bot: Bot):
    await bot.set_my_commands([
        BotCommand(command="start", description="Запустить трекер / профиль"),
        BotCommand(command="goal", description="Посмотреть свою цель"),
        BotCommand(command="stats", description="Статистика за сегодня"),
        BotCommand(command="stats_week", description="Статистика за 7 дней"),
        BotCommand(command="stats_year", description="Статистика за год"),
        BotCommand(command="history", description="Показать последние записи"),
        BotCommand(command="delete", description="Удалить последнюю запись"),
        BotCommand(command="reset", description="Очистить записи за сегодня"),
        BotCommand(command="reset_week", description="Очистить записи за 7 дней"),
        BotCommand(command="reset_year", description="Очистить записи за год"),
    ])

async def main():
    init_db()
    logging.info("Bot started!")
    await set_default_commands(bot)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
