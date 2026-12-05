# Splus Python Library

کتابخانه‌ای سبک برای ساخت ربات‌های سروش‌پلاس با پایتون، با رابطی ساده و نزدیک به Bot API. این کتابخانه امکانات ارسال پیام و فایل، دریافت آپدیت‌ها، مدیریت دکمه‌ها، مسیریابی پیام‌ها، میان‌افزارها و اجرای ربات با Long Polling یا Webhook را فراهم می‌کند.

> نام فایل کتابخانه در این راهنما `splus.py` است. اگر فایل را با نام دیگری ذخیره کرده‌اید، همان نام را در دستورهای import استفاده کنید.

## فهرست

- [نیازمندی‌ها و نصب](#نیازمندیها-و-نصب)
- [ساخت اولین ربات](#ساخت-اولین-ربات)
- [دریافت پیام و دستور](#دریافت-پیام-و-دستور)
- [مسیریابی با Ctx](#مسیریابی-با-ctx)
- [دکمه‌های شیشه‌ای و Callback](#دکمههای-شیشهای-و-callback)
- [ارسال فایل و رسانه](#ارسال-فایل-و-رسانه)
- [میان‌افزار و محدودسازی دسترسی](#میانافزار-و-محدودسازی-دسترسی)
- [مدیریت خطا](#مدیریت-خطا)
- [گرفتن پاسخ کاربر](#گرفتن-پاسخ-کاربر)
- [تنظیمات Bot](#تنظیمات-bot)
- [اجرای Webhook](#اجرای-webhook)
- [توقف و بستن اتصال](#توقف-و-بستن-اتصال)
- [نکات مهم](#نکات-مهم)

## نیازمندی‌ها و نصب

- Python 3.9 یا جدیدتر
- دسترسی اینترنت به API سروش‌پلاس
- توکن ربات
- پکیج `requests`

نصب وابستگی:

```bash
python -m pip install requests
```

فایل `splus.py` را کنار فایل اصلی پروژه قرار دهید:

```text
my-bot/
├── splus.py
└── main.py
```

## ساخت اولین ربات

```python
from splus import Bot

TOKEN = "YOUR_BOT_TOKEN"
bot = Bot(TOKEN)

@bot.on_command("start")
def start(message):
    bot.send_message(
        message.chat.id,
        "سلام! به ربات خوش آمدید."
    )

if __name__ == "__main__":
    bot.run()
```

ربات را اجرا کنید:

```bash
python main.py
```

متد `run()` دریافت آپدیت‌ها را با روش Long Polling شروع می‌کند و تا زمان توقف برنامه فعال می‌ماند.

## دریافت پیام و دستور

کتابخانه چند نوع handler ساده دارد:

### دستورها

```python
@bot.on_command("help")
def help_command(message):
    bot.send_message(message.chat.id, "راهنمای ربات")
```

دستورهای دارای آرگومان نیز از طریق `message.text` قابل پردازش‌اند:

```python
@bot.on_command("say")
def say(message):
    text = message.text.partition(" ")[2]
    bot.send_message(message.chat.id, text or "متنی وارد نشده است.")
```

### پیام‌های جدید

```python
@bot.on_message
def on_message(message):
    if message.text:
        bot.send_message(message.chat.id, f"پیام شما: {message.text}")
```

### پیام‌های ویرایش‌شده

```python
@bot.on_edited_message
def edited(message):
    print("Edited:", message.text)
```

### پیام جدید یا ویرایش‌شده

```python
@bot.on_any_message
def any_message(message):
    print(message.chat_id, message.content)
```

### Callbackها و همه آپدیت‌ها

```python
@bot.on_callback
def callback(query):
    print(query.data)

@bot.on_update
def update(update):
    print(update.update_id)
```

## مسیریابی با Ctx

علاوه بر handlerهای بالا، می‌توانید از مسیریاب مبتنی بر `Ctx` استفاده کنید. در این روش اطلاعات پیام، کاربر و چت در یک شیء یکپارچه در دسترس است.

```python
from splus import Bot

bot = Bot("YOUR_BOT_TOKEN")

@bot.cmd("start")
def start(ctx):
    ctx.reply(f"سلام {ctx.first_name}!")

@bot.hears(r"سلام|درود")
def greeting(ctx):
    ctx.reply("سلام، خوش آمدید.")

@bot.text
def text_handler(ctx):
    ctx.reply(f"نوشتی: {ctx.text}")

@bot.media
def media_handler(ctx):
    ctx.reply("رسانه دریافت شد.")

@bot.edited
def edited_handler(ctx):
    print("Edited message:", ctx.text)

bot.run()
```

ویژگی‌های پرکاربرد `Ctx`:

| ویژگی یا متد | کاربرد |
|---|---|
| `ctx.user` | اطلاعات فرستنده |
| `ctx.chat` | اطلاعات چت |
| `ctx.user_id` | شناسه کاربر |
| `ctx.chat_id` | شناسه چت |
| `ctx.first_name` | نام کاربر |
| `ctx.full_name` | نام کامل کاربر |
| `ctx.username` | نام کاربری |
| `ctx.is_private` | خصوصی بودن چت |
| `ctx.is_group` | گروهی بودن چت |
| `ctx.text` | متن یا کپشن پیام |
| `ctx.command` | نام دستور تشخیص‌داده‌شده |
| `ctx.args` | آرگومان‌های دستور به‌صورت لیست |
| `ctx.arg_string` | متن کامل بعد از دستور |
| `ctx.data` | داده Callback |
| `ctx.reply(text)` | پاسخ به پیام فعلی |
| `ctx.send(text)` | ارسال پیام به چت فعلی |
| `ctx.answer(text)` | پاسخ به Callback |
| `ctx.edit(text)` | ویرایش پیام فعلی |
| `ctx.delete()` | حذف پیام فعلی |
| `ctx.typing()` | نمایش وضعیت در حال نوشتن |
| `ctx.ask(prompt, timeout)` | ارسال پرسش و انتظار برای پاسخ کاربر |
| `ctx.set(key, value)` / `ctx.get(key)` | نگهداری داده موقت در همان Context |

## دکمه‌های شیشه‌ای و Callback

```python
from splus import Bot, button, inline_keyboard

bot = Bot("YOUR_BOT_TOKEN")

@bot.cmd("menu")
def menu(ctx):
    keyboard = inline_keyboard([
        [button("نمایش وضعیت", callback_data="status")],
        [button("وب‌سایت", url="https://example.com")]
    ])
    ctx.send("یک گزینه انتخاب کنید:", reply_markup=keyboard)

@bot.action("status")
def status(ctx):
    ctx.answer("درخواست دریافت شد")
    ctx.send("ربات فعال است.")

bot.run()
```

برای ساخت داده Callback چندبخشی:

```python
from splus import callback_data, parse_callback_data

data = callback_data("product", 25, "info")
# product:25:info

prefix, parts = parse_callback_data(data)
# prefix == "product"
# parts == ["25", "info"]
```

مقدار `callback_data` باید حداکثر ۶۴ بایت UTF-8 باشد. در صورت بیشتر بودن، تابع `button` خطای `ValueError` می‌دهد.

توابع کمکی دیگر:

- `inline_row(...)`: قرار دادن چند دکمه در یک ردیف
- `inline_grid(columns, ...)`: چیدن دکمه‌ها در چند ستون
- `add_row(keyboard, ...)`: افزودن یک ردیف به کیبورد
- `confirm_keyboard(...)`: ساخت دکمه تأیید و لغو
- `pagination_row(prefix, page, total_pages)`: ساخت ردیف صفحه‌بندی
- `url_button(text, url)`: ساخت دکمه لینک

## ارسال فایل و رسانه

```python
# ارسال عکس
bot.send_photo(chat_id, "photo.jpg", caption="تصویر")

# ارسال فایل
bot.send_document(chat_id, "report.pdf", caption="گزارش")

# ارسال فایل عمومی
bot.send_file(chat_id, "archive.zip")
```

برای ارسال فایل می‌توانید از مسیر فایل محلی یا شناسه فایل پشتیبانی‌شده توسط API استفاده کنید. کتابخانه متدهای ارسال عکس، ویدئو، صوت، ویس، انیمیشن، استیکر، موقعیت مکانی و مخاطب را نیز ارائه می‌کند.

دانلود فایل:

```python
# ذخیره در مسیر مشخص
path = bot.download_file(file_id, dest="downloads/file.bin")

# یا دریافت اطلاعات فایل و دانلود در یک file object
info = bot.get_file(file_id)
```

برای جزئیات پارامترهای هر نوع رسانه، امضای همان متد در `splus.py` را بررسی کنید؛ محدودیت‌ها و قالب‌های قابل قبول تابع API سروش‌پلاس هستند.

## میان‌افزار و محدودسازی دسترسی

میان‌افزارها روی handlerهای مسیریاب `Ctx` اعمال می‌شوند:

```python
from splus import Bot, allow_users, only_private, log_updates

bot = Bot("YOUR_BOT_TOKEN")
bot.use(
    log_updates(),
    allow_users(123456, 987654),
    only_private(),
)

@bot.cmd("admin")
def admin(ctx):
    ctx.reply("دسترسی تأیید شد.")

bot.run()
```

- `allow_users(*ids)`: فقط شناسه‌های مشخص‌شده را عبور می‌دهد.
- `only_private()`: فقط پیام‌های چت خصوصی را عبور می‌دهد.
- `log_updates()`: مدت پردازش و خطاهای handler را در log ثبت می‌کند.

ترتیب ثبت میان‌افزارها مهم است؛ آن‌ها به ترتیب ثبت‌شده اجرا می‌شوند.

## مدیریت خطا

برای دریافت خطاهای handlerهای مسیریاب:

```python
@bot.on_error
def handle_error(ctx, error):
    print("Handler error:", repr(error))
    # در صورت نیاز، خطا را ثبت یا به مدیر اطلاع دهید.
```

خطاهای API معمولاً از نوع `SplusError` هستند:

```python
from splus import SplusError, is_rate_limited, is_forbidden

try:
    bot.send_message(chat_id, "سلام")
except SplusError as error:
    print(error)
    print("Code:", error.error_code)
    print("Description:", error.description)
    print("Retry after:", error.retry_after)

    if is_rate_limited(error):
        print("محدودیت نرخ درخواست")
    elif is_forbidden(error):
        print("دسترسی مجاز نیست")
```

توابع تشخیص خطا: `is_rate_limited`، `is_forbidden` و `is_not_modified`.

## گرفتن پاسخ کاربر

در handler مبتنی بر `Ctx`:

```python
@bot.cmd("name")
def ask_name(ctx):
    try:
        answer = ctx.ask("نام خود را ارسال کنید:", timeout=60)
        ctx.reply(f"نام ثبت‌شده: {answer}")
    except TimeoutError:
        ctx.reply("زمان پاسخ‌گویی تمام شد.")
```

همچنین می‌توانید مستقیماً از `bot.wait_for_message(chat_id, user_id, timeout)` یا `bot.ask(chat_id, user_id, prompt, timeout)` استفاده کنید.

در هر چت و برای هر کاربر، هم‌زمان فقط یک انتظار پاسخ فعال پشتیبانی می‌شود. برای مکالمه‌های پیچیده یا چندمرحله‌ای، وضعیت گفتگو را در برنامه خود مدیریت کنید.

## تنظیمات Bot

سازنده اصلی:

```python
bot = Bot(
    token="YOUR_BOT_TOKEN",
    timeout=30,
    retries=2,
    auto_answer_callback=True,
    workers=8,
    queue_size=64,
    shutdown_timeout=10,
    debug=False,
)
```

| پارامتر | توضیح |
|---|---|
| `token` | توکن ربات |
| `base_url` | آدرس پایه API؛ پیش‌فرض `https://api.splus.ir` |
| `timeout` | مهلت درخواست HTTP |
| `retries` | تعداد تلاش مجدد برای درخواست‌های قابل تکرار |
| `auto_answer_callback` | پاسخ خودکار به Callbackهایی که handler پاسخ نداده است |
| `workers` | تعداد workerهای پردازش آپدیت |
| `queue_size` | ظرفیت صف پردازش آپدیت |
| `min_chat_interval` | حداقل فاصله ارسال‌های مشمول محدودسازی برای هر چت |
| `global_rate` | سقف تقریبی ارسال‌های مشمول محدودسازی در ثانیه؛ صفر یعنی غیرفعال |
| `shutdown_timeout` | مهلت جمع‌شدن workerها هنگام توقف |
| `debug` | فعال‌کردن logهای جزئی‌تر درخواست‌ها |

درخواست‌های خواندنی می‌توانند در شرایط مشخص دوباره امتحان شوند؛ درخواست‌های تغییردهنده در صورت ابهام شبکه به‌صورت خودکار تکرار نمی‌شوند تا احتمال اجرای دوباره عملیاتی مثل ارسال پیام کاهش یابد.

## اجرای Webhook

اگر سرور دارای آدرس عمومی HTTPS دارید، می‌توانید به‌جای Long Polling از Webhook استفاده کنید:

```python
from splus import Bot

bot = Bot("YOUR_BOT_TOKEN")

@bot.cmd("start")
def start(ctx):
    ctx.reply("ربات از طریق Webhook فعال است.")

bot.run_webhook(
    public_url="https://bot.example.com",
    port=8443,
    host="0.0.0.0",
    secret_path="my-private-hook-path",
    secret_token="CHANGE_THIS_SECRET",
)
```

در این حالت باید پورت انتخاب‌شده از بیرون قابل دسترسی باشد و تنظیم DNS، گواهی TLS و Reverse Proxy یا TLS مستقیم را درست انجام دهید. اگر TLS را داخل همین برنامه مدیریت می‌کنید، مسیر `cert_file` و `key_file` را نیز بدهید. مسیر health check داخلی `/healthz` است.

برای استفاده از Webhook، آدرس عمومی و تنظیمات شبکه باید با محیط استقرار شما هماهنگ باشد. از قرار دادن توکن یا مسیر محرمانه Webhook در مخزن عمومی خودداری کنید.

## توقف و بستن اتصال

در اجرای Long Polling، می‌توانید از thread دیگر `bot.stop()` را فراخوانی کنید تا حلقه دریافت آپدیت متوقف شود. در پایان اجرا، کتابخانه صف workerها را جمع می‌کند و اتصال‌های HTTP را می‌بندد.

اگر از متدهای کتابخانه بدون اجرای `run()` استفاده می‌کنید، پس از پایان کار `bot.close()` را صدا بزنید:

```python
bot = Bot("YOUR_BOT_TOKEN")
try:
    me = bot.get_me()
    print(me)
finally:
    bot.close()
```

## نکات مهم

1. توکن ربات را داخل کد عمومی، README، اسکرین‌شات یا Git قرار ندهید. از متغیر محیطی استفاده کنید.
2. این کتابخانه یک wrapper پایتونی برای API سروش‌پلاس است؛ در دسترس بودن هر قابلیت به پشتیبانی API سمت سرویس بستگی دارد.
3. قبل از استفاده در محیط اصلی، ربات را با یک توکن آزمایشی و چت تست بررسی کنید.
4. برای عملیات حساس، خطاهای `SplusError` را مدیریت و رخدادها را log کنید.
5. اگر چند handler از یک روش ثبت استفاده کنند، رفتار و ترتیب اجرای آن‌ها را با دقت بررسی کنید. برای هر بخش از پروژه، ترجیحاً یک سبک مسیریابی مشخص (`on_message` و دوستانش یا `Ctx`) انتخاب کنید.
6. محدودیت اندازه پیام، فایل، Callback و نرخ درخواست ممکن است با تغییرات API سرویس تغییر کند؛ مستندات و پاسخ واقعی API را نیز بررسی کنید.

## نمونه حداقلی با متغیر محیطی

```python
import os
from splus import Bot

TOKEN = os.getenv("SPLUS_BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("متغیر SPLUS_BOT_TOKEN تنظیم نشده است")

bot = Bot(TOKEN)

@bot.cmd("start")
def start(ctx):
    ctx.reply("ربات آماده است.")

bot.run()
```

Linux:

```bash
export SPLUS_BOT_TOKEN="YOUR_BOT_TOKEN"
python main.py
```

Windows PowerShell:

```powershell
$env:SPLUS_BOT_TOKEN = "YOUR_BOT_TOKEN"
python main.py
```

---

**License:** پیش از انتشار عمومی، فایل مجوزی مانند `LICENSE` را با مجوزی که برای پروژه انتخاب کرده‌اید به مخزن اضافه کنید. این README به‌تنهایی مجوز استفاده، تغییر یا توزیع کد ایجاد نمی‌کند.
