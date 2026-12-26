from telegram import BotCommand
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup
)

from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters
)

from openai import OpenAI
from makecorn_service import MakeCornClient, MakeCornError
from billing import init_wallet, get_balance
import asyncio

import tempfile
import sqlite3
import os
import requests
from pypdf import PdfReader
import base64
from pdf2image import convert_from_path

# ==========================
# TOKENS
# ==========================

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
CHAT_MODEL = os.getenv("CHAT_MODEL", "gpt-6.2-sol")

ADMIN_ID = 685333833

client = OpenAI(api_key=OPENAI_API_KEY)

import telegram
import openai

print("Telegram version:", telegram.__version__)
print("OpenAI version:", openai.__version__)
print("Telegram token exists:", bool(TELEGRAM_BOT_TOKEN))
print("OpenAI key exists:", bool(OPENAI_API_KEY))

# ==========================
# DATABASE
# ==========================

db = sqlite3.connect(
    "memory.db",
    check_same_thread=False
)

cursor = db.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS conversations(
    user_id INTEGER,
    role TEXT,
    content TEXT
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS users(
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    join_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
""")

db.commit()

cursor.execute("""
CREATE TABLE IF NOT EXISTS makecorn_adult_consent(
    user_id INTEGER PRIMARY KEY,
    confirmed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
""")
db.commit()
init_wallet("memory.db")

MAX_MEMORY = 20

# ==========================
# MEMORY FUNCTIONS
# ==========================

def save_message(user_id, role, content):
    cursor.execute(
        "INSERT INTO conversations VALUES (?, ?, ?)",
        (user_id, role, content)
    )
    db.commit()

def get_history(user_id):

    cursor.execute("""
    SELECT role, content
    FROM conversations
    WHERE user_id=?
    ORDER BY rowid DESC
    LIMIT ?
    """, (user_id, MAX_MEMORY))

    rows = cursor.fetchall()

    rows.reverse()

    messages = [
        {
            "role": "system",
            "content":
            """
            أنت { AI Bot 🤖 }.

            مساعد ذكي متقدم.
            تتحدث العربية بطلاقة.
            تجيب باحترافية.
            تساعد في البرمجة.
            تساعد في الأعمال.
            تساعد في التصميم.
            تساعد في الدراسة.
            تساعد في كتابة المحتوى.
            """
        }
    ]

    for role, content in rows:
        messages.append({
            "role": role,
            "content": content
        })

    return messages
    
# ==========================
# COMMANDS
# ==========================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    save_user(update.effective_user)

    keyboard = [
        [
            InlineKeyboardButton(
                "🧠 الذاكرة",
                callback_data="memory"
            ),
            InlineKeyboardButton(
                "🗑 مسح الذاكرة",
                callback_data="clear"
            )
        ],
        [
            InlineKeyboardButton(
                "🎨 إنشاء صورة",
                callback_data="image_help"
            )
        ]
    ]

    if update.effective_user.id == ADMIN_ID:
        keyboard.append([
            InlineKeyboardButton(
                "👑 لوحة المشرف",
                callback_data="open_admin"
            )
        ])

    await update.message.reply_text(
    "مرحباً بك،... 👋 \n\n"
    "أنا مساعدك الذكي { AI Bot 🤖 } والذي يعمل بالذكاء الإصطناعي .\n\n"
    "✨ يمكنني مساعدتك في :\n\n"
    "💬 الإجابة على الأسئلة\n"
    "💻 البرمجة وكتابة الأكواد\n"
    "📝 كتابة وتلخيص النصوص\n"
    "🌍 الترجمة\n"
    "🎨 إنشاء الصور\n"
    "📄 تحليل الصور وملفات PDF\n\n"
    "                                             ━━━━━━━━━━━━━━━\n\n"
    "💡 إكتب رسالتك في الأسفل للبدء ..."
        
    )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):

    text = """
الأوامر المتاحة:

/newchat
بدء محادثة جديدة ومسح الذاكرة السابقة

/image 
أذكر وصفاً للصورة لإنشائها 

"""

    await update.message.reply_text(text)


async def newchat(update: Update, context: ContextTypes.DEFAULT_TYPE):

    clear_memory(update.effective_user.id)

    await update.message.reply_text(
        "✅ تم بدء محادثة جديدة ومسح الذاكرة السابقة."
    )


async def memory(update: Update, context: ContextTypes.DEFAULT_TYPE):

    user_id = update.effective_user.id

    cursor.execute(
        "SELECT COUNT(*) FROM conversations WHERE user_id=?",
        (user_id,)
    )

    count = cursor.fetchone()[0]

    await update.message.reply_text(
        f"🧠 عدد الرسائل المحفوظة: {count}"
    )


async def clear(update: Update, context: ContextTypes.DEFAULT_TYPE):

    clear_memory(update.effective_user.id)

    await update.message.reply_text(
        "🗑 تم حذف الذاكرة."
    )


def clear_memory(user_id):

    cursor.execute(
        "DELETE FROM conversations WHERE user_id=?",
        (user_id,)
    )

    db.commit()


def save_user(user):

    cursor.execute(
        """
        INSERT OR REPLACE INTO users
        (user_id, username, first_name)
        VALUES (?, ?, ?)
        """,
        (
            user.id,
            user.username,
            user.first_name
        )
    )

    db.commit()

# ==========================
# BUTTONS
# ==========================

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query

    await query.answer()

    if query.data == "admin_stats":

        cursor.execute("SELECT COUNT(*) FROM users")
        total_users = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM conversations")
        total_messages = cursor.fetchone()[0]

        await query.message.reply_text(
            f"📊 الإحصائيات\n\n"
            f"👥 عدد المستخدمين: {total_users}\n"
            f"🧠 عدد الرسائل المحفوظة: {total_messages}"
        )

    elif query.data == "admin_users":

        cursor.execute("SELECT COUNT(*) FROM users")
        total_users = cursor.fetchone()[0]

        await query.message.reply_text(
            f"👥 عدد المستخدمين: {total_users}"
        )

    elif query.data == "admin_broadcast":

        await query.message.reply_text(
            "📢 ميزة الإذاعة قيد التطوير."
        )

    elif query.data == "clear":

        clear_memory(query.from_user.id)

        await query.message.reply_text(
            "🗑 تم حذف الذاكرة."
        )
        
    elif query.data == "image_help":

        await query.message.reply_text(
            "استخدم:\n/image وصف الصورة"
        )

# ==========================
# CHAT
# ==========================

async def send_long_message(message, text):

    MAX_LENGTH = 4000

    for i in range(0, len(text), MAX_LENGTH):
        await message.reply_text(
            text[i:i + MAX_LENGTH]
        )


async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await makecorn_process_text(update, context):
        return
    try:

        save_user(update.effective_user)

        user_id = update.effective_user.id
        user_message = update.message.text

        save_message(
            user_id,
            "user",
            user_message
        )

        messages = get_history(user_id)

        response = client.responses.create(
            model=CHAT_MODEL,
            input=messages,
            timeout=300
        )

        answer = response.output_text

        save_message(
            user_id,
            "assistant",
            answer
        )
        
        await send_long_message(
            update.message,
            answer
        )
        
    except Exception as e:

        import traceback

        print(traceback.format_exc())

        await update.message.reply_text(
            f"❌ {e}"

        )

# ==========================
# IMAGE GENERATION
# ==========================

async def analyze_photo(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if await makecorn_process_photo(update, context):
        return
    try:

        await update.message.reply_text(
            "🖼 جاري تحليل الصورة..."
        )

        photo = update.message.photo[-1]

        file = await context.bot.get_file(
            photo.file_id
        )

        image_url = file.file_path

        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "صف هذه الصورة بالتفصيل"
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": image_url
                            }
                        }
                    ]
                }
            ]
        )

        answer = response.choices[0].message.content

        await update.message.reply_text(answer)

    except Exception as e:

        print("VISION ERROR:", e)

        await update.message.reply_text(
            f"❌ {e}"
        )
    
# ==========================
# ADMIN PANEL
# ==========================

ADMIN_ID = 685333833

async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:

        await update.message.reply_text(
            "❌ هذا الأمر للمشرف فقط."
        )
        return

    cursor.execute(
        "SELECT COUNT(*) FROM users"
    )
    users = cursor.fetchone()[0]

    cursor.execute(
        "SELECT COUNT(*) FROM conversations"
    )
    messages = cursor.fetchone()[0]

    keyboard = [
        [
            InlineKeyboardButton(
                "📊 الإحصائيات",
                callback_data="admin_stats"
            )
        ],
        [
            InlineKeyboardButton(
                f"👥 المستخدمون ({users})",
                callback_data="admin_users"
            )
        ],
        [
            InlineKeyboardButton(
                f"📢 الإذاعة ({messages})",
                callback_data="admin_broadcast"
            )
        ]
    ]

    await update.message.reply_text(
        "👑 لوحة المشرف",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

# ==========================
# MY ID
# ==========================

async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):

    await update.message.reply_text(
        f"🆔 Your ID:\n{update.effective_user.id}"
    )

# ==========================
# SMART COMMANDS
# ==========================

SMART_COMMANDS = {
    "think": """
فكر بعمق قبل الإجابة.
حلل الموضوع خطوة بخطوة.
""",

    "research": """
قم ببحث وتحليل شامل للموضوع.
اعرض التفاصيل المهمة.
""",

    "debate": """
ناقش الموضوع من عدة وجهات نظر.
اعرض الإيجابيات والسلبيات.
""",

    "translate": """
ترجم النص باحترافية.
""",

    "rewrite": """
أعد صياغة النص بشكل احترافي.
""",

    "seo": """
حسن النص لمحركات البحث SEO.
""",

    "code": """
أنت مبرمج خبير.
اكتب أكواد احترافية.
""",
}

async def smart_command(update, context):

    command = update.message.text.split()[0][1:]
    user_text = " ".join(context.args)

    if not user_text:
        await update.message.reply_text(
            f"استخدم:\n/{command} النص"
        )
        return

    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "system",
                "content": SMART_COMMANDS[command]
            },
            {
                "role": "user",
                "content": user_text
            }
        ]
    )

    await update.message.reply_text(
        response.choices[0].message.content
    )

async def agent(update, context):

    task = " ".join(context.args)

    if not task:
        await update.message.reply_text(
            "استخدم:\n/agent المهمة"
        )
        return

    await update.message.reply_text(
        "🧠 جاري تحليل المهمة..."
    )

    response = client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {
                "role": "system",
                "content": """
أنت وكيل ذكاء اصطناعي مستقل.

قبل الإجابة:

1. افهم الهدف النهائي.
2. قسم المهمة إلى خطوات.
3. نفذ كل خطوة بالتفصيل.
4. راجع النتيجة.
5. قدم أفضل إجابة نهائية.

لا تعط إجابة سريعة.
فكر وخطط أولاً.
"""
            },
            {
                "role": "user",
                "content": task
            }
        ]
    )

    await update.message.reply_text(
        response.choices[0].message.content
    )

# ==========================
# PDF READER
# ==========================

async def analyze_pdf(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    try:

        await update.message.reply_text(
            "📄 جاري قراءة الملف..."
        )

        document = update.message.document

        file = await context.bot.get_file(
            document.file_id
        )

        with tempfile.NamedTemporaryFile(
            suffix=".pdf",
            delete=False
        ) as temp_file:

            pdf_path = temp_file.name

        await file.download_to_drive(pdf_path)

        text = ""

        try:

            with open(pdf_path, "rb") as pdf_file:

                reader = PdfReader(pdf_file)

                for page in reader.pages:

                    page_text = page.extract_text()

                    if page_text:
                        text += page_text + "\n"

        except Exception as pdf_error:

            print("PDF READ ERROR:", pdf_error)

        # ==========================
        # PDF يحتوي نصاً
        # ==========================

        if text.strip():

            if len(text) > 15000:
                text = text[:15000]

            response = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {
                        "role": "system",
                        "content": "لخص الملف بشكل احترافي مع أهم النقاط."
                    },
                    {
                        "role": "user",
                        "content": text
                    }
                ]
            )

            await update.message.reply_text(
                response.choices[0].message.content
            )

            os.remove(pdf_path)
            return

        # ==========================
        # PDF عبارة عن صورة
        # ==========================

        await update.message.reply_text(
            "🖼 الملف يحتوي صوراً، جارٍ تحليل المحتوى..."
        )

        pages = convert_from_path(
            pdf_path,
            first_page=1,
            last_page=1
        )

        image_path = pdf_path + ".png"

        pages[0].save(
            image_path,
            "PNG"
        )

        with open(image_path, "rb") as img:

            image_b64 = base64.b64encode(
                img.read()
            ).decode()

        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text":
                            """
استخرج النص من الصورة إن وجد.
إذا لم يوجد نص فاشرح محتوى الصفحة
ولخصها بشكل احترافي.
"""
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url":
                                f"data:image/png;base64,{image_b64}"
                            }
                        }
                    ]
                }
            ]
        )

        await update.message.reply_text(
            response.choices[0].message.content
        )

        os.remove(pdf_path)
        os.remove(image_path)

    except Exception as e:

        import traceback

        print(traceback.format_exc())

        await update.message.reply_text(
            f"❌ {e}"
        )

async def generate_image(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    try:

        prompt = " ".join(context.args)

        if not prompt:
            await update.message.reply_text(
                "اكتب وصف الصورة بعد الأمر /image"
            )
            return

        await update.message.reply_text(
            "🎨 جاري إنشاء الصورة..."
        )

        result = client.images.generate(
            model="gpt-image-1",
            prompt=prompt,
            size="1024x1024"
        )

        import base64

        image_bytes = base64.b64decode(
            result.data[0].b64_json
        )

        image_path = "generated.png"

        with open(image_path, "wb") as f:
            f.write(image_bytes)

        with open(image_path, "rb") as photo:
            await update.message.reply_photo(photo)

        os.remove(image_path)

    except Exception as e:
        await update.message.reply_text(
            f"❌ {e}"
        )
    

# ==========================
# MAKECORN IMAGE / VIDEO
# ==========================

def makecorn_is_adult_confirmed(user_id):
    cursor.execute("SELECT 1 FROM makecorn_adult_consent WHERE user_id=?", (user_id,))
    return cursor.fetchone() is not None


async def adult_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("تجربة MakeCorn متاحة للمشرف فقط حتى اكتمال نظام أرصدة المستخدمين.")
        return
    keyboard = [[InlineKeyboardButton(
        "أؤكد أن عمري 18+ وأوافق على الشروط", callback_data="mc:adult_ok"
    )]]
    await update.message.reply_text(
        "لاستخدام MakeCorn، أكد أنك بلغت السن القانونية. "
        "لا ترفع إلا صورك الشخصية أو صور شخصيات خيالية مولدة بالذكاء الاصطناعي. "
        "يُمنع استخدام صور أي شخص آخر أو أي محتوى لقاصرين.",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def makecorn_adult_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != ADMIN_ID:
        await query.message.reply_text("هذه الوظيفة للمشرف فقط أثناء الاختبار.")
        return
    cursor.execute(
        "INSERT OR REPLACE INTO makecorn_adult_consent(user_id) VALUES (?)",
        (query.from_user.id,)
    )
    db.commit()
    await query.edit_message_text("تم تسجيل التأكيد. أرسل /models لعرض النماذج.")



async def credits_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    balance = get_balance(user_id, "memory.db")
    await update.message.reply_text(
        f"رصيدك الداخلي: {balance} نقطة.\\n"
        "الشحن والدفع غير مفعّلين بعد؛ لن يتم تنفيذ توليد مدفوع للمستخدمين حالياً."
    )


async def makecorn_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("هذا الأمر للمشرف فقط.")
        return
    try:
        api = MakeCornClient()
        account = await api.account()
        models = await api.models()
        image_count = sum(1 for item in models if item.get("kind") == "image")
        video_count = sum(1 for item in models if item.get("kind") == "video")
        await update.message.reply_text(
            "اتصال MakeCorn ناجح.\n"
            f"الخطة: {account.get('plan', 'غير معروف')}\n"
            f"الرصيد المتاح لدى المزود: {account.get('credits', 'غير معروف')}\n"
            f"السماح بالتوليد: {account.get('canGenerate', False)}\n"
            f"نماذج الصور: {image_count}\n"
            f"نماذج الفيديو: {video_count}\n"
            "لم يتم إنشاء أي صورة أو فيديو في اختبار الاتصال."
        )
    except MakeCornError as exc:
        await update.message.reply_text(f"فشل اختبار اتصال MakeCorn: {exc}")

async def makecorn_models(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("عرض النماذج متاح للمشرف فقط حتى تفعيل محاسبة أرصدة المستخدمين.")
        return
    if not makecorn_is_adult_confirmed(update.effective_user.id):
        await update.message.reply_text("يلزم تأكيد السن والشروط أولاً عبر /adultconfirm")
        return
    try:
        api = MakeCornClient()
        models = await api.models()
        if not models:
            await update.message.reply_text("لا توجد نماذج متاحة لهذا الحساب.")
            return
        context.user_data["mc_models_cache"] = {
            str(m["id"]): m for m in models if m.get("id")
        }
        rows = []
        for model in models:
            kind = model.get("kind")
            icon = "🎬" if kind == "video" else "🖼"
            price = (model.get("credits") or {}).get("default", "متغير")
            label = f"{icon} {model.get('name', model.get('id'))} · {price} رصيد"
            rows.append([InlineKeyboardButton(
                label[:60], callback_data=f"mc:model:{kind}:{model['id']}"
            )])
        await update.message.reply_text(
            "اختر النموذج. الأسعار من MakeCorn وتتغير حسب الإعدادات:",
            reply_markup=InlineKeyboardMarkup(rows)
        )
    except MakeCornError as exc:
        await update.message.reply_text(f"تعذر الاتصال بـ MakeCorn: {exc}")


async def makecorn_model_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    _, _, kind, model_id = query.data.split(":", 3)
    if query.from_user.id != ADMIN_ID:
        await query.message.reply_text("هذه الوظيفة للمشرف فقط أثناء الاختبار.")
        return
    if not makecorn_is_adult_confirmed(query.from_user.id):
        await query.message.reply_text("يلزم تأكيد السن والشروط عبر /adultconfirm")
        return
    model = context.user_data.get("mc_models_cache", {}).get(model_id)
    if not model:
        try:
            model = next((m for m in await MakeCornClient().models(kind)
                          if m.get("id") == model_id), None)
        except MakeCornError as exc:
            await query.message.reply_text(f"تعذر تحميل النموذج: {exc}")
            return
    if not model:
        await query.message.reply_text("النموذج لم يعد متاحاً. أرسل /models للتحديث.")
        return
    context.user_data["mc_selected_model"] = model
    await query.message.reply_text(
        f"تم اختيار {model.get('name', model_id)}. أرسل الوصف كنص، "
        "أو أرسل صورة مع وصفها في التعليق إذا كان النموذج يدعم الصور المرجعية. "
        "استخدم فقط صورك أو صور شخصيات خيالية."
    )


def _duration_setting(model, requested=15):
    """Return the requested duration only when the selected model advertises it."""
    for option in model.get("options", []):
        if option.get("name") == "duration":
            values = option.get("values") or option.get("choices") or []
            supported = set()
            for item in values:
                try:
                    value = int(item.get("value") if isinstance(item, dict) else item)
                    supported.add(value)
                except (TypeError, ValueError):
                    continue
            return requested if requested in supported else None
    # Some model catalogues omit duration when the model uses its fixed default.
    return None


async def makecorn_preflight(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Read-only check: GET account + video model catalogue; never creates a job."""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("هذا الفحص للمشرف فقط.")
        return
    try:
        api = MakeCornClient()
        account = await api.account()
        models = await api.models("video")
        candidates = []
        for model in models:
            if model.get("textToVideo") is not True:
                continue
            duration_ok = _duration_setting(model, 15) == 15
            candidates.append((model, duration_ok))
        lines = [
            "فحص MakeCorn المبدئي (قراءة فقط — لا ينشئ فيديو ولا يخصم رصيداً)",
            f"الخطة: {account.get('plan', 'غير معروفة')}",
            f"canGenerate: {account.get('canGenerate', False)}",
            f"رصيد المزود: {account.get('credits', 'غير معروف')}",
            "نماذج الفيديو النصي:"
        ]
        if not candidates:
            lines.append("لم يظهر نموذج معلن يدعم Text-to-Video.")
        for model, duration_ok in candidates:
            price = model.get("credits", {})
            lines.append(
                f"- {model.get('name', model.get('id'))} [{model.get('id')}]: "
                f"15 ثانية={'مدعومة' if duration_ok else 'غير مثبتة ضمن خيارات النموذج'}؛ "
                f"السعر={price}"
            )
        await update.message.reply_text("\\n".join(lines)[:4000])
    except MakeCornError as exc:
        await update.message.reply_text(
            f"تعذر فحص حساب MakeCorn: {exc}\\n"
            "تأكد من ضبط MAKECORN_API_KEY في Railway. لم يتم إنشاء أي مهمة."
        )



async def _makecorn_wait_and_send(message, api, kind, generation_id):
    status_message = await message.reply_text("⏳ بدأ التوليد. سأرسل النتيجة عند اكتمالها.")
    delay, attempts = (12, 26) if kind == "video" else (3, 20)
    for _ in range(attempts):
        await asyncio.sleep(delay)
        status = (await api.video_status(generation_id) if kind == "video"
                  else await api.image_status(generation_id))
        state = status.get("status")
        if state in ("queued", "processing"):
            continue
        if state == "failed" or status.get("withheld"):
            await status_message.edit_text(
                "تعذر تسليم النتيجة أو حُجبت وفق قواعد المزود. "
                "يعيد MakeCorn أرصدته تلقائياً عند فشل التوليد."
            )
            return
        if state == "succeeded":
            if kind == "video":
                url = status.get("url")
                if url:
                    await message.reply_video(video=url, caption="🎬 تم إنشاء الفيديو")
                else:
                    await status_message.edit_text("اكتمل التوليد دون رابط فيديو.")
            else:
                for url in (status.get("urls") or [])[:4]:
                    await message.reply_photo(photo=url, caption="🖼 تم إنشاء الصورة")
            await status_message.delete()
            return
    await status_message.edit_text(
        "لا تزال المهمة قيد المعالجة. لم أكرر الطلب أو الخصم؛ تحقق من سجل MakeCorn لاحقاً."
    )


async def makecorn_process_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return False
    model = context.user_data.get("mc_selected_model")
    if not model or not update.message or not update.message.text:
        return False
    prompt = update.message.text.strip()
    if not 1 <= len(prompt) <= 4000:
        await update.message.reply_text("الوصف يجب أن يكون بين 1 و4000 حرف.")
        return True
    forbidden = ("underage", "minor", "child", "قاصر", "طفل", "طفلة", "مراهق", "مراهقة")
    if any(term in prompt.lower() for term in forbidden):
        await update.message.reply_text("رُفض الوصف لأنه يشير إلى قاصر.")
        return True
    context.user_data["mc_pending_generation"] = {
        "kind": "text", "prompt": prompt, "model": model
    }
    price = model.get("credits", {})
    await update.message.reply_text(
        f"تأكيد اختبار المشرف\\nالنموذج: {model.get('name', model.get('id'))}\\n"
        f"تكلفة MakeCorn التقديرية بحسب بيانات النموذج: {price}\\n"
        "لن تخصم أرصدة Kasper AI، لكن قد يخصم MakeCorn من رصيد حساب المزود. "
        "هل توافق على بدء التوليد؟",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("تأكيد وبدء الاختبار", callback_data="mc:run_confirm"),
            InlineKeyboardButton("إلغاء", callback_data="mc:run_cancel")
        ]])
    )
    return True


async def makecorn_process_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return False
    model = context.user_data.get("mc_selected_model")
    if not model:
        return False
    if not makecorn_is_adult_confirmed(update.effective_user.id):
        await update.message.reply_text("يلزم تأكيد السن والشروط عبر /adultconfirm")
        return True
    caption = (update.message.caption or "").strip()
    if not caption:
        await update.message.reply_text("أعد إرسال الصورة مع وصفها في التعليق.")
        return True
    if model.get("kind") == "video" and model.get("imageToVideo") is False:
        await update.message.reply_text("هذا النموذج لا يدعم تحويل الصور إلى فيديو.")
        return True
    context.user_data["mc_pending_generation"] = {
        "kind": "photo", "prompt": caption, "model": model,
        "photo_file_id": update.message.photo[-1].file_id
    }
    price = model.get("credits", {})
    await update.message.reply_text(
        f"تأكيد اختبار المشرف باستخدام صورة مرجعية\\nالنموذج: {model.get('name', model.get('id'))}\\n"
        f"تكلفة MakeCorn التقديرية بحسب بيانات النموذج: {price}\\n"
        "لن تخصم أرصدة Kasper AI، لكن قد يخصم MakeCorn من رصيد حساب المزود. "
        "هل توافق على بدء التوليد؟",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("تأكيد وبدء الاختبار", callback_data="mc:run_confirm"),
            InlineKeyboardButton("إلغاء", callback_data="mc:run_cancel")
        ]])
    )
    return True


async def makecorn_run_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != ADMIN_ID:
        await query.message.reply_text("هذا الإجراء للمشرف فقط.")
        return
    if query.data == "mc:run_cancel":
        context.user_data.pop("mc_pending_generation", None)
        await query.edit_message_text("تم إلغاء الاختبار. لم يتم إرسال طلب إلى MakeCorn.")
        return
    if not makecorn_is_adult_confirmed(query.from_user.id):
        await query.edit_message_text("يلزم تأكيد السن والشروط عبر /adultconfirm")
        return
    pending = context.user_data.pop("mc_pending_generation", None)
    if not pending:
        await query.edit_message_text("انتهت صلاحية طلب الاختبار. أعد اختيار النموذج وإرسال الوصف.")
        return
    model = pending["model"]
    prompt = pending["prompt"]
    await query.edit_message_text("تم التأكيد. جارٍ إرسال طلب الاختبار إلى MakeCorn...")
    try:
        api = MakeCornClient()
        if pending["kind"] == "photo":
            tg_file = await context.bot.get_file(pending["photo_file_id"])
            image_bytes = await tg_file.download_as_bytearray()
            image_url = await api.upload_photo(bytes(image_bytes), "image/jpeg")
            if model.get("kind") == "video":
                result = await api.create_video(model["id"], prompt, startFrameUrl=image_url)
                generation_id, kind = result.get("id"), "video"
            else:
                result = await api.create_image(model["id"], prompt, imageUrls=[image_url], count=1)
                generations = result.get("generations") or []
                generation_id = generations[0].get("id") if generations else None
                kind = "image"
        elif model.get("kind") == "video":
            if model.get("textToVideo") is False:
                await query.message.reply_text("هذا النموذج يتطلب صورة بداية؛ أرسل صورة مع الوصف.")
                return
            settings = {}
            duration = _duration_setting(model, 15)
            if duration is not None:
                settings["duration"] = duration
            result = await api.create_video(model["id"], prompt, **settings)
            generation_id, kind = result.get("id"), "video"
        else:
            result = await api.create_image(model["id"], prompt, count=1)
            generations = result.get("generations") or []
            generation_id = generations[0].get("id") if generations else None
            kind = "image"
        if not generation_id:
            raise MakeCornError("لم يُرجع المزود رقم مهمة.")
        context.user_data.pop("mc_selected_model", None)
        await _makecorn_wait_and_send(query.message, api, kind, generation_id)
    except MakeCornError as exc:
        await query.message.reply_text(f"تعذر تنفيذ طلب الاختبار: {exc}")
    except Exception as exc:
        print("MAKECORN GENERATION ERROR:", repr(exc))
        await query.message.reply_text("حدث خطأ أثناء الاختبار. راجع سجل المزود قبل إعادة المحاولة لتجنب تكرار الخصم.")


# ==========================
# RUN
# ==========================

app = ApplicationBuilder().token(
    TELEGRAM_BOT_TOKEN
).build()

app.add_handler(
CommandHandler("start", start)
)

app.add_handler(
    CommandHandler("help", help_command)
)

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):

    text = """
{ AI Bot 🤖 }

الأوامر الأساسية:

/start
بدء البوت

/help
المساعدة

/newchat
بدء محادثة جديدة

/memory
عرض الذاكرة

/clear
مسح الذاكرة

/image وصف الصورة
إنشاء صورة

🧠 الأوامر الذكية:

/think سؤال
تفكير عميق

/research موضوع
بحث وتحليل شامل

/debate موضوع
مناقشة من عدة زوايا

/translate نص
ترجمة

/rewrite نص
إعادة صياغة

/seo نص
تحسين SEO

/code طلب
كتابة أكواد برمجية
"""

    await update.message.reply_text(text)

app.add_handler(
CommandHandler("newchat", newchat)
)

app.add_handler(
CommandHandler("memory", memory)
)

app.add_handler(
CommandHandler("clear", clear)
)

app.add_handler(
CommandHandler("image", generate_image)
)

app.add_handler(CommandHandler("credits", credits_command))
app.add_handler(CommandHandler("adultconfirm", adult_confirm))
app.add_handler(CommandHandler("models", makecorn_models))
app.add_handler(CommandHandler("makecornstatus", makecorn_status))
app.add_handler(CommandHandler("makecornpreflight", makecorn_preflight))
app.add_handler(CallbackQueryHandler(makecorn_adult_callback, pattern=r"^mc:adult_ok$"))
app.add_handler(CallbackQueryHandler(makecorn_run_callback, pattern=r"^mc:run_(confirm|cancel)$"))
app.add_handler(CallbackQueryHandler(makecorn_model_callback, pattern=r"^mc:model:"))

app.add_handler(
CommandHandler("myid", myid)
)

app.add_handler(
CommandHandler("admin", admin)
)

app.add_handler(
    CommandHandler("agent", agent)
)

for cmd in SMART_COMMANDS:
    app.add_handler(
        CommandHandler(
            cmd,
            smart_command
        )
    )
    
app.add_handler(
CallbackQueryHandler(button_handler)
)

app.add_handler(
    MessageHandler(
        filters.PHOTO,
        analyze_photo
    )
)

app.add_handler(
    MessageHandler(
        filters.Document.PDF,
        analyze_pdf
    )
)

app.add_handler(
MessageHandler(
filters.TEXT & ~filters.COMMAND,
chat
)
)

async def set_commands(app):

    commands = [
    BotCommand("start", "بدء الإستخدام"),
    BotCommand("help", "مساعدة"),
    BotCommand("credits", "عرض رصيدك الداخلي"),
    BotCommand("adultconfirm", "تأكيد السن وشروط الاستخدام"),
    BotCommand("models", "عرض نماذج الصور والفيديو"),
    BotCommand("makecornstatus", "اختبار اتصال MakeCorn"),
    BotCommand("makecornpreflight", "فحص دعم فيديو 15 ثانية دون توليد"),

    ]

    await app.bot.set_my_commands(commands)
    
print("🚀 { AI Bot 🤖 } Started")

app.post_init = set_commands

async def error_handler(update, context):

    print("ERROR OCCURRED")

    print(context.error)

app.add_error_handler(error_handler)

app.run_polling(
    drop_pending_updates=True
)
