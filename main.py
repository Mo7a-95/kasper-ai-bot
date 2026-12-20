import asyncio
import base64
import logging
import os
import tempfile
import uuid
from protections import RequestGuard, RateLimitExceeded, ConcurrencyLimitExceeded
from datetime import datetime, timezone
from pathlib import Path

from openai import AsyncOpenAI
from pypdf import PdfReader
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    ApplicationBuilder, CallbackQueryHandler, CommandHandler, ContextTypes,
    MessageHandler, filters,
)

import storage

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
CHAT_MODEL = os.getenv("CHAT_MODEL", "gpt-4o-mini")
VISION_MODEL = os.getenv("VISION_MODEL", "gpt-4o")
IMAGE_MODEL = os.getenv("IMAGE_MODEL", "gpt-image-1")
AGENT_WEB_SEARCH = os.getenv("AGENT_WEB_SEARCH", "true").lower() in {"1", "true", "yes", "on"}
_admin_raw = os.getenv("ADMIN_IDS", os.getenv("ADMIN_ID", ""))
ADMIN_IDS = {int(x.strip()) for x in _admin_raw.split(",") if x.strip().isdigit()}
MAX_PDF_BYTES = int(os.getenv("MAX_PDF_BYTES", str(15 * 1024 * 1024)))
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", "80"))
MAX_SCANNED_PDF_PAGES = int(os.getenv("MAX_SCANNED_PDF_PAGES", "5"))
MAX_PHOTO_BYTES = int(os.getenv("MAX_PHOTO_BYTES", str(10 * 1024 * 1024)))
MAX_PDF_TEXT_CHARS = 15000
MAX_TELEGRAM_TEXT = 4000
CREDIT_COSTS = {'chat': 1, 'vision': 2, 'pdf': 2, 'image': 10, 'agent': 3, 'smart': 1}
RATE_LIMIT_SECONDS = float(os.getenv('RATE_LIMIT_SECONDS', '2'))
MAX_CONCURRENT_PER_USER = int(os.getenv('MAX_CONCURRENT_PER_USER', '2'))
request_guard = RequestGuard(RATE_LIMIT_SECONDS, MAX_CONCURRENT_PER_USER)

if not TELEGRAM_BOT_TOKEN or not OPENAI_API_KEY:
    raise RuntimeError("Missing required TELEGRAM_BOT_TOKEN or OPENAI_API_KEY")

client = AsyncOpenAI(api_key=OPENAI_API_KEY, timeout=90.0, max_retries=2)

SMART_COMMANDS = {
    "think": "فكر بعمق وقدّم إجابة منظمة ومدروسة.",
    "research": "حلل الموضوع بعمق، وميّز الحقائق عن الاستنتاجات. اذكر المصادر إذا استخدمت البحث.",
    "debate": "ناقش الموضوع من وجهات نظر متعددة مع الإيجابيات والسلبيات.",
    "translate": "ترجم النص بدقة واحترافية مع الحفاظ على المعنى.",
    "rewrite": "أعد صياغة النص بأسلوب احترافي وواضح.",
    "seo": "حسّن النص لمحركات البحث دون حشو أو ادعاءات.",
    "code": "تصرف كمبرمج خبير وقدّم حلاً واضحاً وآمناً.",
}


async def db_call(func, *args):
    return await asyncio.to_thread(func, *args)


async def record_usage_safely(user_id, label, amount, success, latency_ms):
    try:
        await db_call(storage.record_usage, user_id, label, amount, success, latency_ms)
    except Exception:
        logger.exception("Usage telemetry write failed user_id=%s service=%s", user_id, label)


async def paid_call(user_id, amount, label, operation, enforce_cooldown=True):
    async with request_guard.slot(user_id, enforce_cooldown=enforce_cooldown):
        reference = f'usage:{uuid.uuid4().hex}'
        try:
            await db_call(storage.spend_credits, user_id, amount, reference, 'usage', label)
        except ValueError as exc:
            raise RuntimeError('INSUFFICIENT_CREDITS') from exc
        started = datetime.now(timezone.utc)
        try:
            result = await operation()
        except Exception:
            try:
                await db_call(storage.apply_credit, user_id, amount, f'refund:{reference}', 'refund', f'Automatic refund: {label}')
            except Exception:
                logger.exception("CRITICAL: automatic refund failed user_id=%s service=%s", user_id, label)
            await record_usage_safely(user_id, label, amount, False, int((datetime.now(timezone.utc)-started).total_seconds()*1000))
            raise
        await record_usage_safely(user_id, label, amount, True, int((datetime.now(timezone.utc)-started).total_seconds()*1000))
        return result


async def reply_for_error(message, exc, fallback="❌ تعذر تنفيذ الطلب حالياً. حاول مرة أخرى لاحقاً."):
    if isinstance(exc, RuntimeError) and str(exc) == "INSUFFICIENT_CREDITS":
        await message.reply_text("💳 رصيدك غير كافٍ. استخدم /balance لمعرفة رصيدك.")
    elif isinstance(exc, (RateLimitExceeded, ConcurrencyLimitExceeded)):
        await message.reply_text(str(exc))
    else:
        await message.reply_text(fallback)

async def send_long_message(message, value):
    value = value or "لم يصل محتوى نصي في الاستجابة."
    for start in range(0, len(value), MAX_TELEGRAM_TEXT):
        await message.reply_text(value[start:start + MAX_TELEGRAM_TEXT])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    await db_call(storage.save_user, user.id, user.username, user.first_name)
    balance = await db_call(storage.get_balance, user.id)
    keyboard = [
        [InlineKeyboardButton("🧠 الذاكرة", callback_data="memory"),
         InlineKeyboardButton("🗑 مسح الذاكرة", callback_data="clear")],
        [InlineKeyboardButton("🎨 إنشاء صورة", callback_data="image_help")],
    ]
    if user.id in ADMIN_IDS:
        keyboard.append([InlineKeyboardButton("👑 لوحة المشرف", callback_data="open_admin")])
    await update.effective_message.reply_text(
        "مرحباً بك 👋\nأنا مساعدك الذكي. أستطيع الإجابة والبرمجة والترجمة "
        "وتلخيص النصوص وتحليل الصور وملفات PDF وإنشاء الصور.\n\n"
        f"اكتب رسالتك أو استخدم /help لعرض الأوامر.\nرصيدك الحالي: {balance} نقطة.",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    commands = [
        "/start — بدء البوت", "/help — المساعدة", "/newchat — محادثة جديدة",
        "/memory — عدد الرسائل المحفوظة", "/clear — مسح الذاكرة",
        "/image وصف الصورة — إنشاء صورة", "/agent المهمة — وكيل تحليل وبحث",
        "/balance — رصيدك", "/plans — الخطط", "/redeem CODE — تفعيل مفتاح",
        "/think أو /research أو /debate أو /translate أو /rewrite أو /seo أو /code",
        "/myid — عرض رقم حساب تيليجرام",
    ]
    await update.effective_message.reply_text("الأوامر المتاحة:\n" + "\n".join(commands))


async def newchat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await db_call(storage.clear_memory, update.effective_user.id)
    await update.effective_message.reply_text("✅ بدأت محادثة جديدة وتم مسح الذاكرة.")


async def memory(update: Update, context: ContextTypes.DEFAULT_TYPE):
    count = await db_call(storage.get_message_count, update.effective_user.id)
    await update.effective_message.reply_text(f"🧠 عدد الرسائل المحفوظة: {count}")


async def clear(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await db_call(storage.clear_memory, update.effective_user.id)
    await update.effective_message.reply_text("🗑 تم حذف الذاكرة.")


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    if data.startswith("admin_") or data == "open_admin":
        if query.from_user.id not in ADMIN_IDS:
            await query.message.reply_text("❌ هذا الإجراء للمشرف فقط.")
            return
        if data == "open_admin":
            keyboard = [
                [InlineKeyboardButton("📊 الإحصائيات", callback_data="admin_stats")],
                [InlineKeyboardButton("👥 المستخدمون", callback_data="admin_users")],
                [InlineKeyboardButton("🔑 المفاتيح", callback_data="admin_keys")],
                [InlineKeyboardButton("📢 الإذاعة", callback_data="admin_broadcast_help")],
            ]
            await query.message.reply_text("👑 لوحة المشرف", reply_markup=InlineKeyboardMarkup(keyboard))
        elif data == "admin_stats":
            stats = await db_call(storage.get_stats)
            await query.message.reply_text(
                f"📊 الإحصائيات\n👥 المستخدمون: {stats['users']}\n🧠 الرسائل: {stats['messages']}\n"
                f"💳 الأرصدة القائمة: {stats['credits_outstanding']}\n⭐ الاشتراكات النشطة: {stats['active_subscriptions']}")
        elif data == "admin_users":
            users, total = await db_call(storage.list_users, 20, 0)
            lines = [f"👥 المستخدمون ({total}):"]
            lines += [f"• {u['user_id']} | @{u['username'] or '—'} | رصيد {u['balance']}" for u in users]
            await send_long_message(query.message, "\n".join(lines))
        elif data == "admin_keys":
            keys = await db_call(storage.list_activation_keys, 15)
            lines = ["🔑 آخر المفاتيح:"]
            lines += [f"• {k['plan_code']} | {k['credits']} نقطة | {k['duration_days']} يوم | {k['status']}" for k in keys]
            await send_long_message(query.message, "\n".join(lines))
        elif data == "admin_broadcast_help":
            await query.message.reply_text("استخدم /broadcast ثم اكتب نص الرسالة بعد الأمر.")
    elif data == "clear":
        await db_call(storage.clear_memory, query.from_user.id)
        await query.message.reply_text("🗑 تم حذف الذاكرة.")
    elif data == "memory":
        count = await db_call(storage.get_message_count, query.from_user.id)
        await query.message.reply_text(f"🧠 عدد الرسائل المحفوظة: {count}")
    elif data == "image_help":
        await query.message.reply_text("استخدم: /image وصف الصورة")


async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    user = update.effective_user
    try:
        await db_call(storage.save_user, user.id, user.username, user.first_name)
        await db_call(storage.save_message, user.id, "user", message.text)
        history = await db_call(storage.get_history, user.id)
        prompt = [{"role": "system", "content":
            "أنت مساعد ذكي تتحدث العربية بطلاقة، وتجيب بوضوح واحترافية. إذا لم تعرف معلومة فصرّح بذلك."}] + history
        response = await paid_call(user.id, CREDIT_COSTS["chat"], "chat", lambda: client.responses.create(model=CHAT_MODEL, input=prompt))
        answer = response.output_text
        if not answer:
            raise RuntimeError("Provider returned an empty text response")
        await db_call(storage.save_message, user.id, "assistant", answer)
        await send_long_message(message, answer)
    except Exception as exc:
        logger.exception("Chat request failed user_id=%s", user.id)
        await reply_for_error(message, exc)


async def analyze_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    try:
        await message.reply_text("🖼 جارٍ تحليل الصورة...")
        photo_file = await context.bot.get_file(message.photo[-1].file_id)
        with tempfile.TemporaryDirectory(prefix="kasper-photo-") as temp_dir:
            path = Path(temp_dir) / "input.jpg"
            await photo_file.download_to_drive(custom_path=str(path))
            if path.stat().st_size > MAX_PHOTO_BYTES:
                await message.reply_text(
                    f"❌ حجم الصورة يتجاوز الحد المسموح ({MAX_PHOTO_BYTES // (1024 * 1024)} MB).")
                return
            raw = path.read_bytes()
        encoded = base64.b64encode(raw).decode("ascii")
        response = await paid_call(update.effective_user.id, CREDIT_COSTS["vision"], "vision", lambda: client.chat.completions.create(
            model=VISION_MODEL,
            messages=[{"role": "user", "content": [
                {"type": "text", "text": "صف هذه الصورة بالتفصيل، ولا تفترض معلومات غير ظاهرة فيها."},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}},
            ]}],
        ))
        await send_long_message(message, response.choices[0].message.content)
    except Exception as exc:
        logger.exception("Image analysis failed user_id=%s", update.effective_user.id)
        await reply_for_error(message, exc, "❌ تعذر تحليل الصورة حالياً.")


async def analyze_pdf(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    document = message.document
    if document.file_size and document.file_size > MAX_PDF_BYTES:
        await message.reply_text(f"❌ الحد الأقصى لحجم PDF هو {MAX_PDF_BYTES // (1024 * 1024)} MB.")
        return
    try:
        await message.reply_text("📄 جارٍ قراءة الملف...")
        remote = await context.bot.get_file(document.file_id)
        with tempfile.TemporaryDirectory(prefix="kasper-pdf-") as temp_dir:
            pdf_path = Path(temp_dir) / "upload.pdf"
            await remote.download_to_drive(custom_path=str(pdf_path))
            if pdf_path.stat().st_size > MAX_PDF_BYTES:
                await message.reply_text(
                    f"❌ الحد الأقصى لحجم PDF هو {MAX_PDF_BYTES // (1024 * 1024)} MB.")
                return
            reader = PdfReader(str(pdf_path))
            page_count = len(reader.pages)
            if page_count > MAX_PDF_PAGES:
                await message.reply_text(f"❌ الملف يتجاوز الحد المسموح ({MAX_PDF_PAGES} صفحة).")
                return
            extracted = "\n".join((page.extract_text() or "") for page in reader.pages)
            if extracted.strip():
                prompt = extracted[:MAX_PDF_TEXT_CHARS]
                response = await paid_call(update.effective_user.id, CREDIT_COSTS["pdf"], "pdf", lambda: client.chat.completions.create(
                    model=CHAT_MODEL,
                    messages=[
                        {"role": "system", "content": "لخص ملف PDF بالعربية، واذكر أهم النقاط بترتيب واضح. نبّه إلى أن النص قد يكون مقتطعاً إذا كان طويلاً."},
                        {"role": "user", "content": prompt},
                    ],
                ))
                await send_long_message(message, response.choices[0].message.content)
                return
            # Bound scanned-page processing to control memory and API cost.
            scanned_count = min(page_count, MAX_SCANNED_PDF_PAGES)
            try:
                from pdf2image import convert_from_path
                pages = await asyncio.to_thread(
                    convert_from_path, str(pdf_path), first_page=1,
                    last_page=scanned_count, dpi=120, fmt="png")
            except Exception:
                logger.exception("PDF rasterization failed (Poppler may be missing)")
                await message.reply_text(
                    "❌ تعذر قراءة الملف المصوّر. قد يحتاج الخادم إلى تثبيت Poppler؛ "
                    "جرّب ملف PDF يحتوي نصاً قابلاً للتحديد.")
                return
            image_content = [{"type": "text", "text":
                f"استخرج النص واشرح محتوى صفحات ملف PDF المصوّر. تمت معالجة أول {scanned_count} من {page_count} صفحة."}]
            for index, page in enumerate(pages, start=1):
                image_path = Path(temp_dir) / f"page-{index}.png"
                page.save(image_path, "PNG")
                encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
                image_content.append({"type": "image_url", "image_url":
                    {"url": f"data:image/png;base64,{encoded}"}})
            response = await paid_call(update.effective_user.id, CREDIT_COSTS["pdf"], "scanned_pdf", lambda: client.chat.completions.create(
                model=VISION_MODEL,
                messages=[{"role": "user", "content": image_content}],
            ))
            result_text = response.choices[0].message.content or ""
            if scanned_count < page_count:
                result_text += f"\n\nملاحظة: تمت معالجة {scanned_count} صفحات فقط من أصل {page_count} بسبب حد الصفحات المصوّرة."
            await send_long_message(message, result_text)
    except Exception as exc:
        logger.exception("PDF analysis failed user_id=%s", update.effective_user.id)
        await reply_for_error(message, exc, "❌ تعذر تحليل ملف PDF. تأكد من سلامة الملف وحاول مجدداً.")


async def generate_image(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    prompt = " ".join(context.args).strip()
    if not prompt:
        await message.reply_text("اكتب وصف الصورة بعد الأمر /image")
        return
    try:
        await message.reply_text("🎨 جارٍ إنشاء الصورة...")
        result = await paid_call(update.effective_user.id, CREDIT_COSTS["image"], "image", lambda: client.images.generate(model=IMAGE_MODEL, prompt=prompt, size="1024x1024"))
        if not result.data or not result.data[0].b64_json:
            raise RuntimeError("Image provider returned no image data")
        image_bytes = base64.b64decode(result.data[0].b64_json)
        with tempfile.TemporaryDirectory(prefix="kasper-generated-") as temp_dir:
            path = Path(temp_dir) / "generated.png"
            path.write_bytes(image_bytes)
            with path.open("rb") as photo:
                await message.reply_photo(photo=photo)
    except Exception as exc:
        logger.exception("Image generation failed user_id=%s", update.effective_user.id)
        await reply_for_error(message, exc, "❌ تعذر إنشاء الصورة حالياً.")


async def smart_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    command = update.effective_message.text.split()[0][1:]
    user_text = " ".join(context.args).strip()
    if not user_text:
        await update.effective_message.reply_text(f"استخدم: /{command} النص")
        return
    try:
        response = await paid_call(update.effective_user.id, CREDIT_COSTS["smart"], "smart:" + command, lambda: client.chat.completions.create(
            model=CHAT_MODEL,
            messages=[{"role": "system", "content": SMART_COMMANDS[command]},
                      {"role": "user", "content": user_text}],
        ))
        await send_long_message(update.effective_message, response.choices[0].message.content)
    except Exception as exc:
        logger.exception("Smart command failed: %s user_id=%s", command, update.effective_user.id)
        await reply_for_error(update.effective_message, exc)


async def agent(update: Update, context: ContextTypes.DEFAULT_TYPE):
    task = " ".join(context.args).strip()
    if not task:
        await update.effective_message.reply_text("استخدم: /agent المهمة")
        return
    try:
        await update.effective_message.reply_text("🧠 جارٍ تحليل المهمة...")
        instructions = (
            "أنت وكيل بحث وتحليل. افهم المطلوب، وحدد ما يحتاج إلى تحقق حديث، "
            "واستخدم أداة البحث على الويب عند الحاجة. افصل الحقائق المدعومة عن "
            "الاستنتاجات، واذكر الروابط أو أسماء المصادر التي ظهرت في نتائج البحث. "
            "إذا لم تستخدم البحث فلا تدّع أنك تحققت من معلومات حديثة. اختم بخطوات عملية."
        )
        request = {
            "model": CHAT_MODEL,
            "instructions": instructions,
            "input": task,
        }
        if AGENT_WEB_SEARCH:
            request["tools"] = [{"type": "web_search_preview"}]
            request["tool_choice"] = "auto"
        try:
            response = await paid_call(update.effective_user.id, CREDIT_COSTS["agent"], "agent", lambda: client.responses.create(**request))
        except Exception:
            if not AGENT_WEB_SEARCH:
                raise
            logger.warning("Agent web search unavailable; retrying without web tool", exc_info=True)
            request.pop("tools", None)
            request.pop("tool_choice", None)
            response = await paid_call(update.effective_user.id, CREDIT_COSTS['agent'], 'agent_fallback', lambda: client.responses.create(**request), enforce_cooldown=False)
        await send_long_message(update.effective_message, response.output_text)
    except Exception as exc:
        logger.exception("Agent request failed user_id=%s", update.effective_user.id)
        await reply_for_error(update.effective_message, exc, "❌ تعذر تحليل المهمة حالياً.")


async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.effective_message.reply_text("❌ هذا الأمر للمشرف فقط.")
        return
    stats = await db_call(storage.get_stats)
    keyboard = [
        [InlineKeyboardButton("📊 الإحصائيات", callback_data="admin_stats")],
        [InlineKeyboardButton("👥 المستخدمون", callback_data="admin_users")],
        [InlineKeyboardButton("🔑 المفاتيح", callback_data="admin_keys")],
        [InlineKeyboardButton("📢 الإذاعة", callback_data="admin_broadcast_help")],
    ]
    await update.effective_message.reply_text(
        f"👑 لوحة المشرف\nالمستخدمون: {stats['users']} | الرسائل: {stats['messages']}",
        reply_markup=InlineKeyboardMarkup(keyboard))



async def balance_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    balance = await db_call(storage.get_balance, user_id)
    subscriptions = await db_call(storage.list_subscriptions, user_id)
    active = [s for s in subscriptions if s["status"] == "active" and s["expires_at"] > datetime.now(timezone.utc).isoformat()]
    lines = [f"💳 رصيدك: {balance} نقطة."]
    lines.extend([f"⭐ اشتراك {s['plan_code']} حتى {s['expires_at'][:10]}" for s in active])
    if not active:
        lines.append("لا يوجد اشتراك نشط حالياً.")
    await update.effective_message.reply_text("\n".join(lines))


async def plans_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "📦 الخطط المتاحة عبر مفاتيح التفعيل:\n"
        "• STARTER: رصيد حسب المفتاح.\n"
        "• PRO: رصيد ومدة اشتراك يحددها المفتاح.\n"
        "استخدم /redeem الرمز لتفعيل مفتاح صالح.")


async def redeem_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.effective_message.reply_text("استخدم: /redeem رمز_التفعيل")
        return
    try:
        result = await db_call(storage.redeem_activation_key, update.effective_user.id, context.args[0])
        text = f"✅ تم التفعيل.\nأضيف: {result['credits_added']} نقطة.\nرصيدك: {result['balance']} نقطة.\nالخطة: {result['plan_code']}"
        if result["expires_at"]:
            text += f"\nينتهي الاشتراك: {result['expires_at'][:10]}"
        await update.effective_message.reply_text(text)
    except ValueError:
        await update.effective_message.reply_text("❌ مفتاح غير صالح أو سبق استخدامه.")


async def key_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.effective_message.reply_text("❌ هذا الأمر للمشرف فقط.")
        return
    try:
        credits, days = int(context.args[0]), int(context.args[1])
        count = int(context.args[2]) if len(context.args) > 2 else 1
        plan = context.args[3].upper() if len(context.args) > 3 else ("PRO" if days else "STARTER")
        keys = await db_call(storage.create_activation_keys, count, credits, days, plan, update.effective_user.id)
        await send_long_message(update.effective_message, "🔑 احفظ المفاتيح الآن؛ لن تُعرض مرة أخرى:\n" + "\n".join(keys))
    except (ValueError, IndexError):
        await update.effective_message.reply_text("الاستخدام: /key عدد_النقاط مدة_الأيام [عدد_المفاتيح] [اسم_الخطة]")


async def credit_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.effective_message.reply_text("❌ هذا الأمر للمشرف فقط.")
        return
    try:
        target, amount = int(context.args[0]), int(context.args[1])
        reason = " ".join(context.args[2:]) or "Admin adjustment"
        result = await db_call(storage.apply_credit, target, amount, "admin:" + uuid.uuid4().hex, "admin_adjustment", reason)
        await update.effective_message.reply_text(f"✅ رصيد {target}: {result['balance']} نقطة.")
    except (ValueError, IndexError):
        await update.effective_message.reply_text("الاستخدام: /credit user_id مقدار_التغيير سبب_التعديل")


async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.effective_message.reply_text("❌ هذا الأمر للمشرف فقط.")
        return
    body = " ".join(context.args).strip()
    if not body:
        await update.effective_message.reply_text("استخدم: /broadcast نص الرسالة")
        return
    users, _ = await db_call(storage.list_users, 100000, 0)
    sent = failed = 0
    for item in users:
        try:
            await context.bot.send_message(chat_id=item["user_id"], text=body)
            sent += 1
        except Exception:
            failed += 1
            logger.warning("Broadcast failed for user_id=%s", item["user_id"], exc_info=True)
        await asyncio.sleep(0.04)
    await update.effective_message.reply_text(f"📢 تم الإرسال: {sent} | تعذر الإرسال: {failed}")


async def usage_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.effective_message.reply_text("❌ هذا الأمر للمشرف فقط.")
        return
    summary = await db_call(storage.get_usage_summary, 24)
    await update.effective_message.reply_text(
        f"📈 استخدام آخر 24 ساعة\nالطلبات: {summary['requests']}\n"
        f"الناجحة: {summary['successful']} | الفاشلة: {summary['failed']}\n"
        f"النقاط المستهلكة: {summary['credits']}\nمتوسط زمن المزود: {summary['avg_latency_ms']} ms")


async def health_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.effective_message.reply_text("❌ هذا الأمر للمشرف فقط.")
        return
    stats = await db_call(storage.get_stats)
    await update.effective_message.reply_text(
        "🩺 فحص التطبيق\nالحالة: يعمل\nقاعدة البيانات: متاحة\n"
        f"المستخدمون: {stats['users']}\nالطلبات النشطة: {request_guard.active_total}")


async def revoke_key_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.effective_message.reply_text("❌ هذا الأمر للمشرف فقط.")
        return
    if not context.args:
        await update.effective_message.reply_text("الاستخدام: /revoke_key رمز_التفعيل")
        return
    revoked = await db_call(storage.revoke_activation_key, context.args[0])
    await update.effective_message.reply_text("✅ تم إلغاء المفتاح." if revoked else "لم يتم العثور على مفتاح نشط بهذا الرمز.")


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(f"🆔 Your ID: {update.effective_user.id}")


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error("Unhandled Telegram update error", exc_info=context.error)


async def post_init(application):
    await application.bot.set_my_commands([
        BotCommand("start", "بدء الاستخدام"), BotCommand("help", "المساعدة"),
        BotCommand("newchat", "محادثة جديدة"), BotCommand("memory", "عرض الذاكرة"),
        BotCommand("clear", "مسح الذاكرة"), BotCommand("image", "إنشاء صورة"),
        BotCommand("admin", "لوحة المشرف"), BotCommand("balance", "رصيدك"), BotCommand("redeem", "تفعيل مفتاح"), BotCommand("plans", "الخطط"),
        BotCommand("usage", "استخدام النظام للمشرف"), BotCommand("health", "حالة النظام للمشرف"),\n        BotCommand("revoke_key", "إلغاء مفتاح تفعيل غير مستخدم"),
    ])


def build_application():
    storage.init_db()
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("newchat", newchat))
    app.add_handler(CommandHandler("memory", memory))
    app.add_handler(CommandHandler("clear", clear))
    app.add_handler(CommandHandler("image", generate_image))
    app.add_handler(CommandHandler("myid", myid))
    app.add_handler(CommandHandler("balance", balance_command))
    app.add_handler(CommandHandler("plans", plans_command))
    app.add_handler(CommandHandler("redeem", redeem_command))
    app.add_handler(CommandHandler("key", key_command))
    app.add_handler(CommandHandler("credit", credit_command))
    app.add_handler(CommandHandler("broadcast", broadcast_command))
    app.add_handler(CommandHandler("usage", usage_command))
    app.add_handler(CommandHandler("health", health_command))
    app.add_handler(CommandHandler("revoke_key", revoke_key_command))
    app.add_handler(CommandHandler("admin", admin))
    app.add_handler(CommandHandler("agent", agent))
    for command in SMART_COMMANDS:
        app.add_handler(CommandHandler(command, smart_command))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.PHOTO, analyze_photo))
    app.add_handler(MessageHandler(filters.Document.PDF, analyze_pdf))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))
    app.add_error_handler(error_handler)
    return app


if __name__ == "__main__":
    build_application().run_polling(drop_pending_updates=False)
