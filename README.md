# Sustainable Careers UK Telegram Bot

Безкоштовний збирач вакансій для Telegram-каналу. Публікує щоденну добірку о 08:00 за лондонським часом через GitHub Actions.

## Налаштування

Додайте у GitHub repository secrets:

- `TELEGRAM_BOT_TOKEN` — токен від `@BotFather` (не публікуйте його в коді).
- `TELEGRAM_CHAT_ID` — `@username` каналу або числовий ID.

Бот має бути адміністратором каналу з правом публікувати дописи.

## Запуск локально

```bash
python3 -m pip install -r requirements.txt
TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=@channel python3 src/main.py
```

GitHub Actions запускає скрипт щогодини, а він публікує лише в інтервалі 08:00–08:09 за `Europe/London`, тому перехід на літній/зимовий час враховується автоматично.

## Як виглядає добірка

До 20 нових вакансій за запуск: до п’яти карток на сторінку. Перша сторінка має кнопки переходу, наступні приходять без звуку й мають кнопку повернення. Кнопки працюють у каналах і супергрупах Telegram.

## Локальний попередній перегляд

Щоб отримати кандидатів без публікації в Telegram:

```bash
python3 src/main.py --preview
```

Тести (без звернень до Telegram або джерел вакансій):

```bash
python3 -m unittest discover -s tests -v
```
