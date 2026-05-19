import logging
import os
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, ContextTypes
)
from smspool_api import SMSPoolAPI

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ["BOT_TOKEN"]
SMSPOOL_API_KEY = os.environ["SMSPOOL_API_KEY"]

api = SMSPoolAPI(SMSPOOL_API_KEY)

# { user_id: { order_id, number } }
active_orders: dict = {}


def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🇨🇴 Kolombiya Numarası Al", callback_data="get_number")],
        [InlineKeyboardButton("💰 Bakiye", callback_data="balance")],
        [InlineKeyboardButton("📋 Aktif Siparişim", callback_data="my_order")],
    ])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 *SMSPool Bot'a Hoş Geldiniz!*\n\n"
        "Kolombiya sanal numarası alıp SMS doğrulama kodlarını buradan takip edebilirsiniz.",
        parse_mode="Markdown",
        reply_markup=main_menu()
    )


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    chat_id = query.message.chat_id
    data = query.data

    if data == "get_number":
        await get_number(query, context, user_id, chat_id)

    elif data == "balance":
        await show_balance(query)

    elif data == "my_order":
        await show_my_order(query, user_id)

    elif data.startswith("cancel_"):
        order_id = data.replace("cancel_", "")
        await cancel_number(query, context, user_id, order_id)

    elif data == "menu":
        await query.edit_message_text(
            "📱 *Ana Menü*",
            parse_mode="Markdown",
            reply_markup=main_menu()
        )


async def get_number(query, context, user_id, chat_id):
    if user_id in active_orders:
        o = active_orders[user_id]
        await query.edit_message_text(
            f"⚠️ Zaten aktif bir numaranız var!\n\n"
            f"📞 `{o['number']}`\n"
            f"Önce mevcut numarayı silin.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🗑️ Numarayı Sil", callback_data=f"cancel_{o['order_id']}")],
                [InlineKeyboardButton("🔙 Menü", callback_data="menu")],
            ])
        )
        return

    await query.edit_message_text("⏳ Numara aranıyor, lütfen bekleyin...")

    result = api.order_number(country="Colombia", service="any")

    if not result or result.get("success") == 0 or "error" in result:
        err = result.get("message") or result.get("error") or "Bilinmeyen hata"
        await query.edit_message_text(
            f"❌ Numara alınamadı:\n`{err}`",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Menü", callback_data="menu")]
            ])
        )
        return

    order_id = str(result.get("order_id", ""))
    number = str(result.get("number", ""))

    active_orders[user_id] = {"order_id": order_id, "number": number}

    await query.edit_message_text(
        f"✅ *Numara Alındı!*\n\n"
        f"📞 Numara: `{number}`\n"
        f"🆔 Sipariş: `{order_id}`\n"
        f"🇨🇴 Ülke: Kolombiya\n\n"
        f"⏳ SMS bekleniyor... Gelince otomatik bildirim alırsınız.",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🗑️ Numarayı Sil", callback_data=f"cancel_{order_id}")],
            [InlineKeyboardButton("🔙 Menü", callback_data="menu")],
        ])
    )

    # Her 10 saniyede SMS kontrol et, max 20 dakika
    context.application.job_queue.run_repeating(
        poll_sms,
        interval=10,
        first=10,
        data={"user_id": user_id, "order_id": order_id, "chat_id": chat_id},
        name=f"sms_{user_id}",
    )


async def poll_sms(context: ContextTypes.DEFAULT_TYPE):
    d = context.job.data
    user_id = d["user_id"]
    order_id = d["order_id"]
    chat_id = d["chat_id"]

    if user_id not in active_orders:
        context.job.schedule_removal()
        return

    result = api.check_sms(order_id)
    if not result:
        return

    status = result.get("status", 0)
    sms_code = result.get("sms", "")

    # SMS geldi
    if sms_code and str(sms_code).strip():
        context.job.schedule_removal()
        number = active_orders.pop(user_id, {}).get("number", "")
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                f"📩 *SMS Alındı!*\n\n"
                f"📞 Numara: `{number}`\n"
                f"💬 İçerik:\n`{sms_code}`"
            ),
            parse_mode="Markdown",
            reply_markup=main_menu()
        )

    # Süre doldu / iptal
    elif int(status) in [2, 4, 5]:
        context.job.schedule_removal()
        active_orders.pop(user_id, {})
        await context.bot.send_message(
            chat_id=chat_id,
            text="⏰ Süre doldu, SMS alınamadı. Numara otomatik silindi.",
            reply_markup=main_menu()
        )


async def cancel_number(query, context, user_id, order_id):
    # Job'u durdur
    for job in context.application.job_queue.get_jobs_by_name(f"sms_{user_id}"):
        job.schedule_removal()

    api.cancel_order(order_id)
    active_orders.pop(user_id, {})

    await query.edit_message_text(
        "🗑️ *Numara Silindi.*\nYeni numara almak için menüyü kullanabilirsiniz.",
        parse_mode="Markdown",
        reply_markup=main_menu()
    )


async def show_balance(query):
    result = api.get_balance()
    if not result or "error" in result:
        await query.edit_message_text(
            "❌ Bakiye alınamadı.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Menü", callback_data="menu")]])
        )
        return

    balance = result.get("balance", "?")
    await query.edit_message_text(
        f"💰 *Bakiye Bilgisi*\n\n"
        f"💵 Mevcut: `{balance}$`",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Menü", callback_data="menu")]])
    )


async def show_my_order(query, user_id):
    if user_id not in active_orders:
        await query.edit_message_text(
            "📋 Aktif sipariş yok.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Menü", callback_data="menu")]])
        )
        return

    o = active_orders[user_id]
    await query.edit_message_text(
        f"📋 *Aktif Siparişiniz*\n\n"
        f"📞 Numara: `{o['number']}`\n"
        f"🆔 Sipariş: `{o['order_id']}`\n"
        f"⏳ SMS bekleniyor...",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🗑️ Numarayı Sil", callback_data=f"cancel_{o['order_id']}")],
            [InlineKeyboardButton("🔙 Menü", callback_data="menu")],
        ])
    )


def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(button_handler))
    logger.info("Bot başlatıldı...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
