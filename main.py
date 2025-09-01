import asyncio
import logging
import imagehash
import json
import uuid
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, F, types
from aiogram.enums import ChatType, ContentType
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.token import TokenValidationError
from PIL import Image
import os

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

API_TOKEN = ''
ADMIN_ID = None
CHANNEL_ID = None

photo_storage = {}
HASH_STORAGE_FILE = "hash_storage.json"
SCHEDULED_POSTS_FILE = "scheduled_posts.json"
hash_storage = {}
scheduled_posts = []
user_planning = {}

if os.path.exists(HASH_STORAGE_FILE):
    with open(HASH_STORAGE_FILE, "r", encoding="utf-8") as f:
        hash_storage = json.load(f)
else:
    with open(HASH_STORAGE_FILE, "w", encoding="utf-8") as f:
        json.dump(hash_storage, f, indent=2)

if os.path.exists(SCHEDULED_POSTS_FILE):
    with open(SCHEDULED_POSTS_FILE, "r", encoding="utf-8") as f:
        scheduled_posts = json.load(f)

def save_scheduled_posts():
    with open(SCHEDULED_POSTS_FILE, "w", encoding="utf-8") as f:
        json.dump(scheduled_posts, f, indent=2)

def save_hash_storage():
    with open(HASH_STORAGE_FILE, "w", encoding="utf-8") as f:
        json.dump(hash_storage, f, indent=2)

try:
    bot = Bot(token=API_TOKEN)
except TokenValidationError:
    logging.error("Неверный токен бота!")
    raise SystemExit("Неверный токен бота!")

dp = Dispatcher()

@dp.message(Command("plan"))
async def plan_command(message: Message):
    user_planning[message.from_user.id] = {
        'photos': [],
        'times': [],
        'active': True
    }
    await message.answer("Режим планирования активирован. Отправь время публикации (например: 8 9 10:30 14) и фото. Потом нажми 'Стоп'.")

@dp.message(F.text & (F.chat.type == ChatType.PRIVATE))
async def receive_schedule(message: Message):
    if message.from_user.id in user_planning and user_planning[message.from_user.id]['active']:
        times = []
        for part in message.text.split():
            try:
                if ':' in part:
                    hour, minute = map(int, part.split(':'))
                else:
                    hour, minute = int(part), 0
                if 0 <= hour < 24 and 0 <= minute < 60:
                    times.append({'hour': hour, 'minute': minute})
            except:
                continue
        if times:
            user_planning[message.from_user.id]['times'] = times
            time_strs = ", ".join(f"{t['hour']:02}:{t['minute']:02}" for t in times)
            await message.answer(f"Приняты часы публикации: {time_strs}")

@dp.message(F.content_type == ContentType.PHOTO, F.chat.type == ChatType.PRIVATE)
async def receive_planned_photo(message: Message):
    if message.from_user.id in user_planning and user_planning[message.from_user.id]['active']:
        photo = message.photo[-1]
        file_info = await bot.get_file(photo.file_id)
        file_path = file_info.file_path
        downloaded_file = await bot.download_file(file_path)
        temp_filename = f"temp_{uuid.uuid4().hex}.jpg"
        with open(temp_filename, 'wb') as f:
            f.write(downloaded_file.read())
        with Image.open(temp_filename) as img:
            img_hash = str(imagehash.phash(img))
        os.remove(temp_filename)
        for old_hash in hash_storage.values():
            old_hash_obj = imagehash.hex_to_hash(old_hash)
            new_hash_obj = imagehash.hex_to_hash(img_hash)
            if old_hash_obj - new_hash_obj <= 5:
                caption = "Фото загружено (копия!)"
                break
        else:
            caption = "Фото загружено (уникальное)"
        user_planning[message.from_user.id]['photos'].append({
            'file_id': photo.file_id,
            'hash': img_hash
        })
        hash_storage[str(uuid.uuid4())] = img_hash
        save_hash_storage()
        idx = len(user_planning[message.from_user.id]['photos']) - 1
        markup = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🛑 Стоп", callback_data=f"stop_planning_{message.from_user.id}"),
                InlineKeyboardButton(text="🗑️ Удалить", callback_data=f"delete_photo_{message.from_user.id}_{idx}")
            ]
        ])
        await message.answer_photo(photo.file_id, caption=caption, reply_markup=markup)

@dp.callback_query(F.data.startswith("stop_planning_"))
async def stop_planning_callback(callback: CallbackQuery):
    user_id = int(callback.data.split("_")[2])
    if callback.from_user.id != user_id:
        return await callback.answer("Это не твои данные!")
    await stop_planning(callback.message)

@dp.callback_query(F.data.startswith("delete_photo_"))
async def delete_photo_callback(callback: CallbackQuery):
    parts = callback.data.split("_")
    user_id = int(parts[2])
    photo_idx = int(parts[3])
    if callback.from_user.id != user_id:
        return await callback.answer("Это не твои данные!")
    plan = user_planning.get(user_id)
    if not plan or photo_idx >= len(plan['photos']):
        return await callback.answer("Фото не найдено!")
    removed_photo = plan['photos'].pop(photo_idx)
    for key, val in list(hash_storage.items()):
        if val == removed_photo['hash']:
            del hash_storage[key]
            save_hash_storage()
            break
    await callback.message.edit_text(
        f"Фото под индексом {photo_idx + 1} удалено из плана. Осталось {len(plan['photos'])} фото."
    )
    await callback.answer("Фото удалено из плана.")

@dp.message(F.text.lower() == "стоп")
async def stop_planning(message: Message):
    plan = user_planning.get(message.from_user.id)
    if not plan or not plan['photos'] or not plan['times']:
        return await message.answer("Нет данных для планирования.")
    now = datetime.now()
    day_offset = 0
    idx = 0
    while idx < len(plan['photos']):
        for t in plan['times']:
            if idx >= len(plan['photos']):
                break
            dt = (now + timedelta(days=day_offset)).replace(hour=t['hour'], minute=t['minute'], second=0, microsecond=0)
            scheduled_posts.append({
                'file_id': plan['photos'][idx]['file_id'],
                'timestamp': dt.isoformat()
            })
            idx += 1
        day_offset += 1
    save_scheduled_posts()
    del user_planning[message.from_user.id]
    await message.answer("Фото запланированы.")

@dp.message(F.content_type == ContentType.PHOTO, F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
async def catch_photo(message: Message):
    try:
        photo = message.photo[-1]
        photo_key = str(uuid.uuid4())[:8]
        file_info = await bot.get_file(photo.file_id)
        file_path = file_info.file_path
        downloaded_file = await bot.download_file(file_path)
        temp_filename = f"temp_{photo_key}.jpg"
        with open(temp_filename, 'wb') as f:
            f.write(downloaded_file.read())
        with Image.open(temp_filename) as img:
            img_hash = str(imagehash.phash(img))
        os.remove(temp_filename)
        new_hash_obj = imagehash.hex_to_hash(img_hash)
        for h_key, h_val in hash_storage.items():
            try:
                old_hash_obj = imagehash.hex_to_hash(h_val)
            except Exception as e:
                logging.warning(f"Невалидный хеш в хранилище: {h_val} ({e})")
                continue
            if old_hash_obj - new_hash_obj <= 5:
                markup = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="✅ Всё равно одобрить", callback_data=f"approve_{photo_key}")],
                    [InlineKeyboardButton(text="❌ Удалить как дубликат", callback_data=f"reject_{photo_key}")]
                ])
                photo_msg = await bot.send_photo(
                    chat_id=ADMIN_ID,
                    photo=photo.file_id,
                    caption=f"⚠️ Возможный дубликат от @{message.from_user.username or message.from_user.full_name}"
                )
                btns_msg = await bot.send_message(
                    chat_id=ADMIN_ID,
                    text="Действие с фото-дубликатом:",
                    reply_markup=markup
                )
                photo_storage[photo_key] = {
                    'file_id': photo.file_id,
                    'hash': img_hash,
                    'admin_photo_msg_id': photo_msg.message_id,
                    'admin_btns_msg_id': btns_msg.message_id,
                    'admin_chat_id': ADMIN_ID
                }
                return

        photo_msg = await bot.send_photo(
            chat_id=ADMIN_ID,
            photo=photo.file_id,
            caption=f"От: @{message.from_user.username or message.from_user.full_name}"
        )
        markup = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve_{photo_key}")],
            [InlineKeyboardButton(text="❌ Удалить", callback_data=f"reject_{photo_key}")]
        ])
        btns_msg = await bot.send_message(
            chat_id=ADMIN_ID,
            text="Действие с фото:",
            reply_markup=markup
        )
        photo_storage[photo_key] = {
            'file_id': photo.file_id,
            'hash': img_hash,
            'admin_photo_msg_id': photo_msg.message_id,
            'admin_btns_msg_id': btns_msg.message_id,
            'admin_chat_id': ADMIN_ID
        }
    except Exception as e:
        logging.error(f"Ошибка обработки фото из группы: {e}")


@dp.callback_query(F.data.startswith("approve_") | F.data.startswith("reject_"))
async def process_moderation(callback: CallbackQuery):
    try:
        action, photo_key = callback.data.split('_', 1)
        photo_data = photo_storage.get(photo_key)
        if not photo_data:
            return await callback.answer("Фото не найдено!")
        if action == "reject":
            try:
                await bot.delete_message(
                    chat_id=photo_data['admin_chat_id'],
                    message_id=photo_data['admin_photo_msg_id']
                )
                await bot.delete_message(
                    chat_id=photo_data['admin_chat_id'],
                    message_id=photo_data['admin_btns_msg_id']
                )
            except Exception as e:
                logging.warning(f"Ошибка при удалении сообщений админа: {e}")
            await callback.answer("Фото удалено из ЛС! 🗑️")
        elif action == "approve":
            await bot.send_photo(
                chat_id=CHANNEL_ID,
                photo=photo_data['file_id']
            )
            hash_storage[str(uuid.uuid4())] = photo_data['hash']
            save_hash_storage()
            await callback.answer("Фото одобрено! ✅")
        del photo_storage[photo_key]
    except Exception as e:
        logging.error(f"Ошибка модерации: {e}")
        await callback.answer("Ошибка обработки!")

async def scheduler():
    while True:
        now = datetime.now()
        to_post = [post for post in scheduled_posts if datetime.fromisoformat(post['timestamp']) <= now]
        for post in to_post:
            try:
                await bot.send_photo(chat_id=CHANNEL_ID, photo=post['file_id'])
                scheduled_posts.remove(post)
                save_scheduled_posts()
            except Exception as e:
                logging.error(f"Ошибка при отправке запланированного фото: {e}")
        await asyncio.sleep(30)

async def main():
    logging.info("Start polling")
    await bot.delete_webhook(drop_pending_updates=True)
    asyncio.create_task(scheduler())
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
