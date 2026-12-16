import os
import re
import sys
import shutil
import difflib
import threading
import time
import random
import subprocess
import tempfile
import requests
import telebot
import redis
from telebot import types
from flask import Flask
from datetime import datetime, timezone, timedelta
from urllib.parse import quote

BOT_TOKEN = os.environ.get('BOT_TOKEN')
RENDER_URL = os.environ.get('RENDER_EXTERNAL_URL')
REDIS_URL = os.environ.get('REDIS_URL')
SECRET_PHRASE = os.environ.get('SECRET_PHRASE', '')
FOTO_LINK = os.environ.get('FOTO_LINK', '')

if not BOT_TOKEN:
    raise ValueError("Не найден BOT_TOKEN")

bot = telebot.TeleBot(BOT_TOKEN)
app = Flask(__name__)

r = None
if REDIS_URL:
    r = redis.from_url(REDIS_URL, decode_responses=True)

start_time = datetime.now(timezone(timedelta(hours=5)))
messages_count = 0

MUSIC_DIR = os.environ.get(
    "MUSIC_DIR",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "songs"),
)
MAX_AUDIO_BYTES = 49 * 1024 * 1024
SEARCH_TIMEOUT = 90
SEARCH_DEADLINE = 180
active_searches = set()

DOTA_FACTS = [
    "Первая версия Dota вышла в 2003 году как мод для Warcraft III.",
    "В Dota 2 больше 127 героев, и каждый год добавляют новых. В 2026-м году еще небыло нового героя.",
    "The International 2021 имел призовой фонд больше 40 миллионов долларов.",
    "Название Dota расшифровывается как Defense of the Ancients.",
    "Первым героем, добавленным в Dota 2 после релиза, был Meepo.",
    "Самая долгая профессиональная игра в Dota 2 длилась больше 3 часов.",
    "Слово «Ancient» в названии игры означает древних, которых нужно защищать.",
    "Anti-Mage и Terrorblade в первой Dota были братьями-близнецами и использовали одну модель — Иллидана.",
    "Invoker в Dota 2 носит имя Карл. В первой Dota у него было 31 заклинание.",
    "Sven получил имя в честь датского бодибилдера Свена Одегора Карлсена.",
    "Pangolier — прототип реального животного панголина, которое находится под угрозой исчезновения.",
    "Никто из героев не видел настоящего лица Juggernaut — его нет даже в файлах игры.",
    "Pudge был добавлен в DotA 30 апреля 2004 года. Изначально у него не было хука — он был некромантом.",
    "Wraith King до 13 декабря 2013 года носил имя Skeleton King.",
    "Согласно лору оригинальной Dota, Артас представлен двумя героями: Omniknight (светлый) и Abaddon (тёмный). Wraith King к Артасу отношения не имеет.",
    "Самый крупный призовой фонд в истории киберспорта — The International 2021, больше 40 миллионов долларов.",
    "Победителем TI 2021 стала команда Team Spirit, заработавшая 18,2 миллиона долларов.",
    "Dota 2 лидирует по общему количеству разыгранных призовых среди всех киберспортивных дисциплин — более 319 миллионов долларов.",
    "Рекорд пикового онлайна в Steam — 1,29 миллиона человек (февраль 2016 года).",
    "Три человека(Miposhka, Collapse и Yatoro) из команды Team Spirit стали трехкратными победителями TI, забрав в награду Aegis в 2021, 2023 и 2026 году",
]

GAMES = {
    "dota": (570, "Dota 2"),
    "cs2": (730, "Counter-Strike 2"),
    "pubg": (578080, "PUBG: BATTLEGROUNDS"),
    "apex": (1172470, "Apex Legends"),
    "rust": (252490, "Rust"),
    "gta": (271590, "GTA V"),
    "tf2": (440, "Team Fortress 2"),
    "monsterhunter": (2246340, "Monster Hunter Wilds"),
    "battlefield6": (2807960, "Battlefield 6"),
    "borderlands4": (1285190, "Borderlands 4"),
    "marvelrivals": (2767030, "Marvel Rivals"),
    "arcraiders": (1808500, "ARC Raiders"),
    "repo": (3241660, "R.E.P.O."),
    "schedule1": (3164500, "Schedule I"),
    "callofduty": (1938090, "Call of Duty"),
    "peak": (3527290, "PEAK"),
    "terraria": (105600, "Terraria"),
    "stardew": (413150, "Stardew Valley"),
    "left4dead2": (550, "Left 4 Dead 2"),
    "baldursgate3": (1086940, "Baldur's Gate 3"),
    "cyberpunk": (1091500, "Cyberpunk 2077"),
    "eldenring": (1245620, "Elden Ring"),
    "hogwarts": (990080, "Hogwarts Legacy"),
    "palworld": (1623730, "Palworld"),
    "blackmyth": (2358720, "Black Myth: Wukong"),
    "hollowknight": (1030300, "Hollow Knight: Silksong"),
    "splitfiction": (2001120, "Split Fiction"),
    "warfrane": (230410, "Warframe"),
    "deadbydaylight": (381210, "Dead by Daylight"),
    "helldivers2": (553850, "Helldivers 2"),
}


def get_users():
    if not r:
        return []
    try:
        return list(r.smembers('bot_users'))
    except Exception as e:
        print(f"Redis get_users error: {e}")
        return []


def save_user(user_id):
    if not r:
        return
    try:
        r.sadd('bot_users', str(user_id))
    except Exception as e:
        print(f"Redis save_user error: {e}")


def remove_user(user_id):
    if not r:
        return
    try:
        r.srem('bot_users', str(user_id))
    except Exception as e:
        print(f"Redis remove_user error: {e}")


def get_last_gid():
    if not r:
        return ""
    try:
        return r.get('last_dota_news_gid') or ""
    except Exception as e:
        print(f"Redis get_last_gid error: {e}")
        return ""


def save_last_gid(gid):
    if not r:
        return
    try:
        r.set('last_dota_news_gid', gid)
    except Exception as e:
        print(f"Redis save_last_gid error: {e}")


def get_news_subs(appid):
    if not r:
        return []
    try:
        return list(r.smembers(f'news_sub:{appid}'))
    except Exception as e:
        print(f"Redis get_news_subs error: {e}")
        return []


def toggle_news_sub(user_id, appid, subscribe=True):
    if not r:
        return
    try:
        if subscribe:
            r.sadd(f'news_sub:{appid}', str(user_id))
        else:
            r.srem(f'news_sub:{appid}', str(user_id))
    except Exception as e:
        print(f"Redis toggle_news_sub error: {e}")


def check_all_news():
    while True:
        if not r:
            print("Redis не настроен, авто-рассылка отключена")
            time.sleep(15 * 60)
            continue

        for key, (appid, name) in GAMES.items():
            try:
                users = get_news_subs(appid)
                if not users:
                    continue

                url = (
                    f"https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
                    f"?appid={appid}&count=1&format=json"
                )
                data = requests.get(url, timeout=10).json()
                items = data.get('appnews', {}).get('newsitems', [])
                if not items:
                    continue

                latest = items[0]
                gid_key = f'last_news_gid:{appid}'
                last_gid = r.get(gid_key) or ""

                if not last_gid:
                    r.set(gid_key, latest['gid'])
                    continue

                if latest['gid'] == last_gid:
                    continue

                title = latest['title']
                url_news = latest.get('url', '')
                date = datetime.fromtimestamp(
                    latest['date'], tz=timezone(timedelta(hours=5))
                ).strftime('%d.%m.%Y %H:%M')

                msg = (
                    f"🔥 *Новое обновление {name}!*\n\n"
                    f"📌 {title}\n"
                    f"🕐 {date}\n"
                    f"🔗 [Читать полностью]({url_news})"
                )

                sent = 0
                for uid in users:
                    try:
                        bot.send_message(uid, msg, parse_mode="Markdown")
                        sent += 1
                    except Exception as e:
                        print(f"Не удалось отправить {uid}: {e}")
                        if "blocked" in str(e).lower() or "chat not found" in str(e).lower():
                            toggle_news_sub(uid, appid, subscribe=False)

                r.set(gid_key, latest['gid'])
                print(f"[{name}] разослано {sent} юзерам")
            except Exception as e:
                print(f"Ошибка проверки новостей {name}: {e}")

        time.sleep(15 * 60)


@app.route('/')
def index():
    return "Bot is running"


@app.route('/health')
def health():
    return "OK"


@bot.message_handler(commands=['start'])
def send_welcome(message):
    global messages_count
    messages_count += 1
    save_user(message.from_user.id)

    response = (
        "Приветик, я специализируюсь на разных задачах.\n"
        "Одна из них это поиск музыки.\n"
        "Так же я умею проверять обновления в игре DOTA 2 /updates.\n"
        "Еще я специализируюсь на других командах, можете посмотреть поставив символ слеш в строку.\n"
        "Важно знать что бот находится еще в разработке и будет дорабатываться"
    )
    bot.reply_to(message, response)


@bot.message_handler(commands=['status'])
def send_status(message):
    global messages_count
    messages_count += 1
    save_user(message.from_user.id)

    now = datetime.now(timezone(timedelta(hours=5)))
    uptime = now - start_time
    total_seconds = int(uptime.total_seconds())

    days = total_seconds // 86400
    hours = (total_seconds % 86400) // 3600
    minutes = (total_seconds % 3600) // 60

    status_text = (
        f"📊 *Статус бота:*\n\n"
        f"✅ Статус: Работает\n"
        f"⏱ Время работы: {days}д {hours}ч {minutes}мин\n"
        f"📨 Обработано сообщений: {messages_count}\n"
        f"🕐 Текущее время (Екб): {now.strftime('%H:%M:%S')}"
    )
    bot.reply_to(message, status_text, parse_mode="Markdown")


@bot.message_handler(commands=['roll'])
def send_roll(message):
    global messages_count
    messages_count += 1
    save_user(message.from_user.id)
    number = random.randint(1, 100)
    bot.reply_to(message, f"🎲 Выпало: *{number}*", parse_mode="Markdown")


@bot.message_handler(commands=['ping'])
def send_ping(message):
    global messages_count
    messages_count += 1
    save_user(message.from_user.id)
    bot.reply_to(message, "🏓 Pong!")


@bot.message_handler(commands=['viperrall'])
def send_viperrall(message):
    global messages_count
    messages_count += 1
    save_user(message.from_user.id)

    url = "https://soundcloud.com/lem-happy/sets/viperr-vse-trek?si=44da472403fc41308cdefd49c4f0e4e7&utm_source=clipboard&utm_medium=text&utm_campaign=social_sharing"
    response = (
        "🎵 *Все треки VIPERR в одном плейлисте, без блюра и даже те которых нету на Spotify и Яндекс музыке:*\n\n"
        f"🔗 [VIPERR — все треки]({url})"
    )
    bot.reply_to(message, response, parse_mode="Markdown")


waiting_for_phrase = set()


@bot.message_handler(commands=['vospom'])
def send_vospom(message):
    global messages_count
    messages_count += 1
    save_user(message.from_user.id)

    waiting_for_phrase.add(message.from_user.id)

    response = (
        "Привет мне из будущего.\n"
        "Я думаю ты не просто так вспомнил эту команду.\n"
        "Чтобы получить доступ тебе нужно будет ввести кодовую фразу.\n"
        "Это то, о чем ты думал и жалел что не успел сказать.\n\n"
        "Напиши кодовую фразу следующим сообщением."
    )
    bot.reply_to(message, response)


@bot.message_handler(
    func=lambda m: m.from_user.id in waiting_for_phrase
    and m.content_type == 'text'
)
def check_vospom_phrase(message):
    global messages_count
    messages_count += 1

    if message.text.strip().lower() == SECRET_PHRASE.lower():
        waiting_for_phrase.discard(message.from_user.id)
        bot.reply_to(
            message,
            f"Молодец, ты вспомнил то что хотел.\n\nВот твоя ссылка:\n{FOTO_LINK}"
        )
    else:
        bot.reply_to(
            message,
            "Нет, думай о том времени. Подумай ещё раз и напиши /vospom заново."
        )
        waiting_for_phrase.discard(message.from_user.id)


@bot.message_handler(commands=['updates'])
def send_updates(message):
    global messages_count
    messages_count += 1
    save_user(message.from_user.id)

    try:
        url = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?appid=570&count=1&format=json"
        response = requests.get(url, timeout=10)
        data = response.json()

        if 'appnews' in data and 'newsitems' in data['appnews'] and len(data['appnews']['newsitems']) > 0:
            latest_news = data['appnews']['newsitems'][0]
            title = latest_news['title']
            url_news = latest_news.get('url', '')
            date = datetime.fromtimestamp(
                latest_news['date'], tz=timezone(timedelta(hours=5))
            ).strftime('%d.%m.%Y %H:%M')

            msg = (
                f"📰 *Последнее обновление Dota 2:*\n\n"
                f"📌 *{title}*\n"
                f"🕐 {date}\n"
                f"🔗 [Читать полностью]({url_news})"
            )
            bot.reply_to(message, msg, parse_mode="Markdown")
        else:
            bot.reply_to(message, "Обновлений пока нет.")
    except Exception as e:
        bot.reply_to(message, f"Ошибка получения обновлений: {e}")


@bot.message_handler(commands=['news'])
def cmd_news(message):
    global messages_count
    messages_count += 1
    save_user(message.from_user.id)

    args = message.text.split()[1:]
    if not args:
        lines = ["📰 *Доступные игры:*\n"]
        for key, (_, name) in GAMES.items():
            lines.append(f"`{key}` — {name}")
        lines.append("\nИспользование:")
        lines.append("`/news dota` — подписаться")
        lines.append("`/news off dota` — отписаться")
        bot.reply_to(message, "\n".join(lines), parse_mode="Markdown")
        return

    off = False
    if args[0].lower() == 'off':
        off = True
        args = args[1:]

    if not args or args[0].lower() not in GAMES:
        bot.reply_to(
            message,
            "❌ Неизвестная игра. Напиши `/news` без аргументов, чтобы увидеть список."
        )
        return

    key = args[0].lower()
    appid, name = GAMES[key]
    toggle_news_sub(message.from_user.id, appid, subscribe=not off)

    action = "отписал" if off else "подписал"
    bot.reply_to(
        message,
        f"✅ Я {action} тебя на новости *{name}*",
        parse_mode="Markdown"
    )


@bot.inline_handler(func=lambda q: True)
def inline_handler(query):
    results = []
    q_text = query.query.lower().strip()

    if not q_text or "факт" in q_text or "dota" in q_text:
        fact = random.choice(DOTA_FACTS)
        results.append(
            types.InlineQueryResultArticle(
                id='fact',
                title='🎲 Случайный факт о Dota 2',
                description=fact[:100] + ('...' if len(fact) > 100 else ''),
                input_message_content=types.InputTextMessageContent(
                    message_text=f"🎮 *Факт о Dota 2:*\n\n{fact}",
                    parse_mode='Markdown'
                )
            )
        )

    if not q_text or "новост" in q_text or "news" in q_text:
        results.append(
            types.InlineQueryResultArticle(
                id='news_dota',
                title='📰 Новости Dota 2',
                description='Последнее обновление из Steam',
                input_message_content=types.InputTextMessageContent(
                    message_text="📰 Хочешь новости Dota 2? Напиши боту /updates или /news dota"
                )
            )
        )

    if not q_text or "мем" in q_text or "meme" in q_text:
        try:
            meme_data = requests.get("https://meme-api.com/gimme", timeout=10).json()
            if meme_data.get('url'):
                results.append(
                    types.InlineQueryResultPhoto(
                        id='meme',
                        photo_url=meme_data['url'],
                        thumbnail_url=meme_data['url'],
                        title='😂 Случайный мем',
                        description=meme_data.get('title', '')[:100],
                        caption=f"😂 {meme_data.get('title', 'Мем')}\n🔗 r/{meme_data.get('subreddit', 'memes')}"
                    )
                )
        except Exception as e:
            print(f"Инлайн мем ошибка: {e}")

    if "погод" in q_text or "weather" in q_text:
        try:
            weather = requests.get(
                "https://api.open-meteo.com/v1/forecast"
                "?latitude=56.85&longitude=60.61&current=temperature_2m,wind_speed_10m",
                timeout=10
            ).json()
            temp = weather['current']['temperature_2m']
            wind = weather['current']['wind_speed_10m']
            results.append(
                types.InlineQueryResultArticle(
                    id='weather',
                    title=f'🌡 Погода в Екатеринбурге: {temp}°C',
                    description=f'Ветер: {wind} км/ч',
                    input_message_content=types.InputTextMessageContent(
                        message_text=f"🌡 *Погода в Екатеринбурге:* {temp}°C\n💨 Ветер: {wind} км/ч",
                        parse_mode='Markdown'
                    )
                )
            )
        except Exception as e:
            print(f"Инлайн погода ошибка: {e}")

    if not results:
        results.append(
            types.InlineQueryResultArticle(
                id='default',
                title='🤖 Mini Viperr',
                description='Доступно: факт, новости, мем, погода',
                input_message_content=types.InputTextMessageContent(
                    message_text="Я бот @miniviperr_bot. Напиши мне /start, чтобы узнать что умею."
                )
            )
        )

    try:
        bot.answer_inline_query(query.id, results, cache_time=5)
    except Exception as e:
        print(f"Ошибка инлайн-режима: {e}")


@bot.message_handler(commands=['short'])
def cmd_short(message):
    global messages_count
    messages_count += 1
    save_user(message.from_user.id)

    args = message.text.replace('/short', '', 1).strip()
    if not args or not args.startswith(('http://', 'https://')):
        bot.reply_to(message, "❌ Кинь ссылку: `/short https://example.com/very/long/url`", parse_mode="Markdown")
        return

    try:
        response = requests.get(
            "https://clck.ru/--",
            params={"url": args},
            timeout=10
        )
        if response.ok:
            short_url = response.text.strip()
            bot.reply_to(
                message,
                f"🔗 *Короткая ссылка:*\n`{short_url}`",
                parse_mode="Markdown"
            )
        else:
            bot.reply_to(message, "❌ Сервис не смог сократить ссылку.")
    except Exception as e:
        print(f"Ошибка /short: {e}")
        bot.reply_to(message, "❌ Ошибка при сокращении. Попробуй позже.")


@bot.message_handler(commands=['qr'])
def cmd_qr(message):
    global messages_count
    messages_count += 1
    save_user(message.from_user.id)

    text = message.text.replace('/qr', '', 1).strip()
    if not text:
        bot.reply_to(
            message,
            "❌ Что закодировать? Напиши: `/qr https://example.com` или `/qr привет`",
            parse_mode="Markdown"
        )
        return

    try:
        encoded = quote(text)
        qr_url = f"https://api.qrserver.com/v1/create-qr-code/?size=400x400&data={encoded}"

        bot.send_photo(
            message.chat.id,
            qr_url,
            caption=f"📱 QR-код для:\n`{text[:200]}`",
            parse_mode="Markdown"
        )
    except Exception as e:
        print(f"Ошибка /qr: {e}")
        bot.reply_to(message, "❌ Не удалось сгенерировать QR-код. Попробуй позже.")


def _normalize(text: str) -> str:
    text = text.lower().replace("ё", "е")
    text = re.sub(r"[^a-zа-я0-9]+", " ", text)
    return " ".join(text.split())


def _find_ffmpeg():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _search_local(query: str):
    """Ищет аудио в локальной папке songs/ рядом с ботом."""
    if not os.path.isdir(MUSIC_DIR):
        return None
    q = _normalize(query)
    if not q:
        return None

    best_path = None
    best_score = 0.0
    for name in os.listdir(MUSIC_DIR):
        if not name.lower().endswith((".mp3", ".m4a", ".ogg", ".opus", ".flac", ".wav")):
            continue
        title = _normalize(os.path.splitext(name)[0])
        score = difflib.SequenceMatcher(None, q, title).ratio()
        if q in title:
            score = max(score, 0.9)
        if score > best_score:
            best_path = os.path.join(MUSIC_DIR, name)
            best_score = score
    return best_path if best_score >= 0.55 else None


def _soundcloud_candidates(query: str, limit: int = 5):
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--flat-playlist", "--no-warnings", "--ignore-errors",
        "--socket-timeout", "15",
        "--print", "%(webpage_url)s",
        f"scsearch{limit}:{query}",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
    except subprocess.TimeoutExpired:
        return []

    urls = []
    for line in result.stdout.splitlines():
        line = line.strip()
        if line.startswith("http") and line not in urls:
            urls.append(line)

    if not urls:
        error = (result.stderr or "").strip().splitlines()
        if error:
            print(f"SoundCloud поиск не дал результатов: {error[-1]}")
    return urls


def _download_mp3(url: str, tmpdir: str, timeout: int = SEARCH_TIMEOUT):
    """Скачивает трек и конвертирует в mp3. Возвращает (путь, ошибка)."""
    os.makedirs(tmpdir, exist_ok=True)
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--no-playlist", "--no-warnings",
        "-f", "bestaudio[ext=mp3]/bestaudio",
        "--extract-audio", "--audio-format", "mp3", "--audio-quality", "5",
        "--socket-timeout", "20", "--retries", "2",
        "--max-filesize", "45M",
        "-o", os.path.join(tmpdir, "%(title).120s.%(ext)s"),
    ]
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        cmd += ["--ffmpeg-location", ffmpeg]
    cmd.append(url)

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "таймаут скачивания"

    files = [
        os.path.join(tmpdir, name)
        for name in os.listdir(tmpdir)
        if name.lower().endswith(".mp3")
    ]
    if files:
        return max(files, key=os.path.getsize), None

    error = (result.stderr or "").strip().splitlines()
    return None, (error[-1] if error else "не удалось скачать")


def _send_mp3(chat_id: int, path: str, query: str):
    if os.path.getsize(path) > MAX_AUDIO_BYTES:
        bot.send_message(chat_id, "❌ Трек больше 49 МБ — Telegram не примет его файлом.")
        return

    stem = os.path.splitext(os.path.basename(path))[0].strip()
    performer, title = "Mini Viperr", stem or query
    if " - " in stem:
        performer, title = [part.strip() for part in stem.split(" - ", 1)]

    with open(path, "rb") as audio:
        bot.send_audio(
            chat_id,
            audio,
            title=title[:64] or query[:64],
            performer=performer[:64],
            timeout=180,
        )


@bot.message_handler(commands=['search'])
def search_song(message):
    global messages_count
    messages_count += 1
    save_user(message.from_user.id)

    parts = message.text.split(maxsplit=1)
    query = parts[1].strip() if len(parts) > 1 else ""
    if not query:
        bot.reply_to(message, "Укажи название: /search Sunday Morning")
        return

    user_id = message.from_user.id
    if user_id in active_searches:
        bot.reply_to(message, "⏳ Уже ищу по прошлому запросу, подожди немного.")
        return

    active_searches.add(user_id)
    try:
        local_file = _search_local(query)
        if local_file:
            _send_mp3(message.chat.id, local_file, query)
            return

        bot.reply_to(message, f"🔍 Ищу «{query}»...")
        last_error = None
        deadline = time.time() + SEARCH_DEADLINE

        with tempfile.TemporaryDirectory() as tmpdir:
            candidates = _soundcloud_candidates(query)
            for index, url in enumerate(candidates):
                remaining = int(min(SEARCH_TIMEOUT, deadline - time.time()))
                if remaining < 15:
                    break
                path, error = _download_mp3(
                    url, os.path.join(tmpdir, f"cand{index}"), timeout=remaining
                )
                if path:
                    _send_mp3(message.chat.id, path, query)
                    return
                last_error = error

            # Если SoundCloud не дал результата — пробуем YouTube
            remaining = int(min(SEARCH_TIMEOUT, deadline - time.time()))
            if remaining >= 15:
                path, error = _download_mp3(
                    f"ytsearch1:{query}", os.path.join(tmpdir, "yt"), timeout=remaining
                )
                if path:
                    _send_mp3(message.chat.id, path, query)
                    return
                last_error = error or last_error

        bot.reply_to(message, f"❌ Не нашёл «{query}». Попробуй уточнить: исполнитель + название.")
        if last_error:
            print(f"/search '{query}': {last_error}")
    except Exception as e:
        print(f"Ошибка /search: {e}")
        bot.reply_to(message, "❌ Не получилось найти трек. Попробуй позже.")
    finally:
        active_searches.discard(user_id)


@bot.business_message_handler(func=lambda m: m.text and m.text.lower().strip() in ["новости", "news"])
def handle_business_news(message):
    try:
        url = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?appid=570&count=1&format=json"
        response = requests.get(url, timeout=10)
        data = response.json()

        if 'appnews' in data and 'newsitems' in data['appnews'] and len(data['appnews']['newsitems']) > 0:
            latest_news = data['appnews']['newsitems'][0]
            title = latest_news['title']
            url_news = latest_news.get('url', '')
            date = datetime.fromtimestamp(
                latest_news['date'], tz=timezone(timedelta(hours=5))
            ).strftime('%d.%m.%Y %H:%M')

            msg = (
                f"📰 *крч последняя обнова тут вот:*\n\n"
                f"📌 *{title}*\n"
                f"🕐 {date}\n"
                f"🔗 [тут читай все]({url_news})"
            )

            bot.send_message(
                message.chat.id,
                msg,
                parse_mode="Markdown",
                business_connection_id=message.business_connection_id
            )
        else:
            bot.send_message(
                message.chat.id,
                "Обновлений пока нет.",
                business_connection_id=message.business_connection_id
            )
    except Exception as e:
        bot.send_message(
            message.chat.id,
            f"Ошибка получения обновлений: {e}",
            business_connection_id=message.business_connection_id
        )


@bot.business_message_handler(func=lambda m: m.text and m.text.lower().strip() == "кто тебя сделал")
def handle_business_author(message):
    try:
        bot.send_message(
            message.chat.id,
            "Меня сделал @ttaeart и его друг @sh0ck85, в разработке моего кода\n"
            "участвовали эти два человека. Они продумывали каждую мою команду\n"
            "и размышляли как сделать хорошего бота с относительно хорошими\n"
            "функциями с тем учетом что у меня всего 0.1 CPU, а мои создатели "
            "бедные студенты.",
            business_connection_id=message.business_connection_id
        )
    except Exception as e:
        print(f"Ошибка в handle_business_author: {e}")


@bot.business_message_handler(func=lambda m: m.text and m.text.lower().strip() in [
    "что по доте", "дота", "дота факт",
    "dota fact", "dota", "about dota", "dota facts"
])
def handle_business_dota_fact(message):
    try:
        fact = random.choice(DOTA_FACTS)
        bot.send_message(
            message.chat.id,
            f"Знаешь что? {fact}",
            business_connection_id=message.business_connection_id
        )
    except Exception as e:
        print(f"Ошибка в handle_business_dota_fact: {e}")


@bot.message_handler(func=lambda message: True)
def handle_all_messages(message):
    global messages_count
    messages_count += 1
    save_user(message.from_user.id)

    if message.content_type == 'text':
        text = message.text.lower().strip()
        username = message.from_user.username or ""

        if username.lower() in ["sh0ck85", "ttaeart"] and text == "даров":
            bot.reply_to(message, "даров красавчик")
        elif text in ["здравствуйте", "привет"]:
            bot.reply_to(message, "Здравствуйте! Рад вас видеть.")
        elif text == "как дела?":
            bot.reply_to(message, "У меня всё отлично, спасибо! А у вас?")
        elif text == "что делаешь?":
            bot.reply_to(message, "Работаю, обрабатываю сообщения и жду новых команд!")


def run_bot():
    bot.infinity_polling(
        timeout=20,
        long_polling_timeout=30,
        allowed_updates=['message', 'inline_query', 'business_message', 'callback_query']
    )


def keep_alive():
    while True:
        try:
            if RENDER_URL:
                requests.get(RENDER_URL, timeout=5)
        except Exception as e:
            print(f"Ошибка пинга: {e}")
        time.sleep(14 * 60)


if __name__ == "__main__":
    bot_thread = threading.Thread(target=run_bot)
    bot_thread.daemon = True
    bot_thread.start()

    ping_thread = threading.Thread(target=keep_alive)
    ping_thread.daemon = True
    ping_thread.start()

    news_thread = threading.Thread(target=check_all_news)
    news_thread.daemon = True
    news_thread.start()

    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)
