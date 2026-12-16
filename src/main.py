import hashlib
import html
import os
import re
import json
import sys
import time
import warnings
from urllib.parse import urljoin
from datetime import datetime
from zoneinfo import ZoneInfo

import feedparser
import requests
from bs4 import BeautifulSoup, MarkupResemblesLocatorWarning

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
SEEN_PATH = os.environ.get("SEEN_PATH", "seen.json")
LONDON = ZoneInfo("Europe/London")
DAILY_LIMIT = 20
PAGE_SIZE = 5
MESSAGE_LIMIT = 4096
DIGEST_TITLE = "🌱 Вакансії зі сталого розвитку · UK"
HEADERS = {"User-Agent": "SustainableCareersUK/1.0 (+https://github.com/Dimc4ik/sustainable-jobs-uk)"}
QUERIES = [
    'UK "sustainability coordinator" job',
    'UK "sustainability analyst" junior OR graduate',
    'UK "ESG analyst" junior OR graduate',
    'UK "environmental assistant" job',
    'UK "climate" "project assistant" job',
    'UK "graduate sustainability" programme OR scheme',
    'UK "renewable energy" graduate vacancy OR job',
    'UK "environmental consultant" graduate job',
    'UK "sustainability officer" junior OR assistant',
]
BEGINNER = ("entry level", "entry-level", "junior", "graduate", "intern", "internship", "assistant", "trainee", "apprentice")
BLOCKED = ("senior", "lead", "director", "head of", "principal", "manager", "professor", "tenure-track", "faculty")
JOB_TERMS = ("job", "jobs", "vacancy", "vacancies", "role", "roles", "career", "careers", "apply", "position", "recruit", "apprenticeship", "internship", "graduate scheme")
SUSTAINABILITY_TERMS = ("sustainab", "esg", "climate", "environment", "renewable", "green job", "carbon", "net zero", "biodiversity", "energy transition", "csr", "circular economy")
NEWS_TERMS = ("minimum wage", "salary", "salaries", "survey", "crisis", "worklessness", "disappearing", "drop by", "lowest level", "can't find", "average", "ai rise", "ai is", "study finds", "graduates struggle", "unemployment", "insider advice", "future-proof", "young britons", "employers call")
ROLE_TERMS = ("analyst", "assistant", "coordinator", "consultant", "officer", "engineer", "researcher", "specialist", "advisor", "adviser", "graduate programme", "graduate scheme", "project officer", "project assistant")
GUIDE_TERMS = ("careers in", "career tips", "career advice", "tips for students", "find a graduate job", "how to work in", "future careers", "how ", "what ", "why ", "driving the", "pathways")
UK_TERMS = ("uk", "united kingdom", "england", "scotland", "wales", "london", "manchester", "bristol", "birmingham")
warnings.filterwarnings("ignore", category=MarkupResemblesLocatorWarning)


def rss_url(query):
    from urllib.parse import quote_plus
    return "https://news.google.com/rss/search?q=" + quote_plus(query) + "&hl=en-GB&gl=GB&ceid=GB:en"


def clean(text):
    return " ".join(BeautifulSoup(text or "", "html.parser").get_text(" ").split())


def collect_greenjobs():
    response = requests.get("https://www.greenjobs.co.uk/uk/jobs/", headers=HEADERS, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    data = soup.find("script", id="gj-data")
    if not data:
        return []
    jobs = json.loads(data.string or "{}").get("jobs", [])
    result = []
    for job in jobs:
        title = clean(job.get("title", ""))
        level = clean(job.get("level", ""))
        text = f"{title} {job.get('summary', '')} {' '.join(job.get('sectors', []))}".lower()
        early = "graduate" in level.lower() or "early career" in level.lower() or any(word in text for word in ("junior", "trainee", "assistant", "intern", "apprentice", "entry-level"))
        if not early or any(word in title.lower() for word in BLOCKED) or not any(word in text for word in SUSTAINABILITY_TERMS):
            continue
        job_id = str(job.get("id", "")).split(":")[-1]
        result.append({"title": title, "summary": clean(job.get("summary", "")), "link": f"https://www.greenjobs.co.uk/uk/jobs/gj-{job_id}/", "source": "GreenJobs UK", "employer": clean(job.get("employer", "")), "location": clean(job.get("location", "UK")), "salary": clean(job.get("sal_text", ""))})
    return result


def collect_isep():
    response = requests.get("https://www.isepjobs.org/jobs", headers=HEADERS, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    result = []
    for anchor in soup.select('a[href^="/job/"]'):
        title = clean(anchor.get_text(" "))
        if not any(word in title.lower() for word in ("junior", "graduate", "assistant", "intern", "trainee", "apprentice", "entry")):
            continue
        card = anchor.find_parent(class_=lambda value: value and "job-teaser" in (" ".join(value) if isinstance(value, list) else value))
        result.append({"title": title, "summary": clean(card.get_text(" ") if card else title), "link": "https://www.isepjobs.org" + anchor["href"], "source": "ISEP Jobs", "employer": "", "location": "UK", "salary": ""})
    return result


def collect_specialist_board(url, source, selector):
    response = requests.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    result = []
    for anchor in soup.select(selector):
        heading = anchor.select_one("h3.ci-post-title") or anchor
        title = plain_text(heading.get_text(" ", strip=True))
        if not re.search(r"\b(?:junior|graduate|assistant|intern(?:ship)?|trainee(?:ship)?|apprentice(?:ship)?|entry[- ]level)\b", title, re.I):
            continue
        if re.search(r"\b(?:senior|principal|volunteer|unpaid|manager|director)\b", title, re.I):
            continue
        card = anchor.find_parent("article") or anchor
        detail = card.select_one(".leading-6")
        fields = list(detail.find_all("div", recursive=False)) if detail else []
        employer = fields[0].get_text(" ", strip=True) if fields else ""
        metadata = fields[1].find_all("div", recursive=False) if len(fields) > 1 else []
        location = metadata[0].get_text(" ", strip=True) if metadata else ""
        salary = metadata[1].get_text(" ", strip=True) if len(metadata) > 1 else ""
        closing = None
        for field in card.select("p, ul.details li"):
            label, _, value = field.get_text(" ", strip=True).partition(":")
            if label == "Location":
                location = value.strip()
            if label == "Salary":
                salary = value.strip()
            if label == "Closing Date":
                closing = value.strip()
        if closing and re.fullmatch(r"\d{2}/\d{2}/\d{4}", closing):
            if datetime.strptime(closing, "%d/%m/%Y").date() < datetime.now(LONDON).date():
                continue
        if source == "Countryside Jobs Service":
            title, _, employer = title.rpartition(" - ") if " - " in title else (title, "", "")
        result.append({"title": title, "link": urljoin(response.url, anchor["href"]),
                       "source": source, "employer": employer, "location": location,
                       "salary": salary, "summary": ""})
    return result


def collect_environmentjob():
    return collect_specialist_board("https://environmentjob.co.uk/", "Environmentjob", "a.card:has(h3.ci-post-title)[href*='/jobs/']")


def collect_countryside():
    return collect_specialist_board("https://www.countryside-jobs.com/jobs/grade/entry-level", "Countryside Jobs Service", "article.job h2.listing-title a[href^='/job/']")


EMPLOYER_BOARDS = (
    ("Systemiq", "systemiq"),
    ("Watershed", "watershed"),
    ("CarbonChain", "carbonchain"),
    ("OVO Energy", "ovoenergy"),
    ("Octus", "octus"),
    ("Octopus Energy", "octoenergy"),
)
UK_BOARD_LOCATION = re.compile(
    r"\b(?:uk|gb|united kingdom|england|scotland|wales|northern ireland|"
    r"london|edinburgh|glasgow|belfast|cardiff|bristol|manchester|slough)\b", re.I
)
EARLY_BOARD_ROLE = re.compile(
    r"\b(?:junior|graduate|assistant|intern(?:ship)?|trainee(?:ship)?|apprentice(?:ship)?|entry[- ]level)\b", re.I
)


def collect_employer_board(employer, board):
    if board == "octoenergy":
        url = f"https://api.lever.co/v0/postings/{board}?mode=json"
    else:
        url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
    response = requests.get(url, headers=HEADERS, timeout=15)
    response.raise_for_status()
    data = response.json()
    result = []
    for posting in data if board == "octoenergy" else data["jobs"]:
        if board == "octoenergy":
            title = posting["text"]
            locations = posting["categories"]
            location = " / ".join(locations.get("allLocations") or [locations.get("location") or ""])
            link = posting["hostedUrl"]
        else:
            title = posting["title"]
            location = (posting.get("location") or {}).get("name") or ""
            link = posting["absolute_url"]
        if not UK_BOARD_LOCATION.search(location) or not EARLY_BOARD_ROLE.search(title):
            continue
        if re.search(r"\b(?:senior|lead|principal|manager|director|head|speculative)\b", title, re.I):
            continue
        if board == "octus" and not any(term in title.lower() for term in SUSTAINABILITY_TERMS):
            continue
        result.append({"title": title, "link": link, "source": employer,
                       "employer": employer, "location": location, "salary": "", "summary": ""})
    return result


def collect_employer_boards():
    entries = []
    for employer, board in EMPLOYER_BOARDS:
        try:
            matches = collect_employer_board(employer, board)
        except (requests.RequestException, ValueError, KeyError, TypeError):
            print(f"Source unavailable or format changed: {employer}")
            continue
        print(f"{employer}: {len(matches)} matching vacancy(s)")
        entries.extend(matches)
    return entries


def collect():
    items = {}
    for source in (collect_greenjobs, collect_isep, collect_environmentjob, collect_countryside,
                   collect_employer_boards):
        try:
            entries = source()
        except requests.RequestException as error:
            print(f"Source unavailable: {source.__name__}: {error}")
            continue
        for item in entries:
            key = hashlib.sha256((item["title"].lower() + item["link"]).encode()).hexdigest()
            items[key] = item
    return list(items.items())


def telegram_request(method, payload):
    for attempt in range(1, 4):
        try:
            response = requests.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
                json=payload,
                timeout=30,
            )
        except requests.ConnectTimeout:
            if attempt == 3:
                raise RuntimeError(f"Telegram {method}: connection timed out") from None
            time.sleep(attempt * 5)
            continue
        except requests.RequestException:
            # A send may already have succeeded after a read timeout. Don't resend blindly.
            raise RuntimeError(f"Telegram {method}: network error") from None
        if response.status_code == 429 and attempt < 3:
            delay = response.json().get("parameters", {}).get("retry_after", attempt * 5)
            time.sleep(max(1, delay))
            continue
        if not response.ok:
            raise RuntimeError(f"Telegram {method}: HTTP {response.status_code}")
        return response.json()["result"]


def telegram(text, *, silent=False, keyboard=None):
    payload = {
        "chat_id": CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "disable_notification": silent,
    }
    if keyboard:
        payload["reply_markup"] = keyboard
    return telegram_request("sendMessage", payload)


def message_link(message):
    chat = message["chat"]
    if chat["type"] not in {"channel", "supergroup"}:
        return None
    if chat.get("username"):
        base = chat["username"]
    else:
        chat_id = str(chat["id"])
        if not chat_id.startswith("-100"):
            return None
        base = f"c/{chat_id[4:]}"
    return f"https://t.me/{base}/{message['message_id']}"


def shorten(text, limit):
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    prefix = text[:limit - 1]
    boundary = prefix.rfind(" ")
    if boundary >= limit * 0.7:
        prefix = prefix[:boundary]
    return prefix.rstrip(" ,.;:") + "…"


def card(index, item):
    title = item["title"]
    summary = item.get("summary") or ""
    if summary.lower().startswith(title.lower()):
        summary = summary[len(title):].lstrip(" -:–—.")
    title = html.escape(shorten(title, 110))
    details = [
        shorten(item.get("employer"), 64),
        shorten(item.get("location"), 64),
        shorten(item.get("salary"), 64),
    ]
    lines = [f"<b>{index}. {title}</b>"]
    if any(details):
        lines.append(" · ".join(html.escape(detail) for detail in details if detail))
    if summary:
        lines.append(html.escape(shorten(summary, 120)))
    link = html.escape(item["link"], quote=True)
    lines.append(f'<a href="{link}">Переглянути вакансію ↗</a>')
    return "\n".join(lines)


def plain_text(markup):
    return html.unescape(re.sub(r"<[^>]+>", "", markup))


def telegram_length(markup):
    return len(plain_text(markup).encode("utf-16-le")) // 2


def digest_header(now, total, start, end, number, page_total):
    metadata = f"{now:%d.%m.%Y} · Junior / Entry level"
    label = f"{start}–{end} із {total} · Сторінка {number}/{page_total}"
    return f"<b>{DIGEST_TITLE}</b>\n{metadata}\n{label}"


def digest_pages(fresh, now):
    selected = fresh[:DAILY_LIMIT]
    total = len(selected)
    # Reserve space for the largest possible header before the page count is known.
    reserve = telegram_length(digest_header(now, total, total, total, total, total)) + 2
    chunks = []
    chunk, size = [], reserve
    for index, (key, item) in enumerate(selected, 1):
        block = card(index, item)
        cost = telegram_length(block) + 2
        if chunk and (len(chunk) == PAGE_SIZE or size + cost > MESSAGE_LIMIT):
            chunks.append(chunk)
            chunk, size = [], reserve
        chunk.append((key, block))
        size += cost
    if chunk:
        chunks.append(chunk)

    result, first = [], 1
    for number, page in enumerate(chunks, 1):
        last = first + len(page) - 1
        header = digest_header(now, total, first, last, number, len(chunks))
        result.append(("\n\n".join([header] + [block for _, block in page]), [key for key, _ in page]))
        first = last + 1
    return result


def save_seen(seen):
    # Write atomically so an interrupted save doesn't corrupt duplicate history.
    temporary = f"{SEEN_PATH}.tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(sorted(seen), file)
    os.replace(temporary, SEEN_PATH)


def publish_pages(pages, seen):
    messages = []
    try:
        for index, (text, keys) in enumerate(pages):
            url = message_link(messages[0]) if messages else None
            keyboard = {"inline_keyboard": [[{"text": "↖ До першої сторінки", "url": url}]]} if url else None
            if index:
                time.sleep(1.1)
            messages.append(telegram(text, silent=index > 0, keyboard=keyboard))
            seen.update(keys)
            save_seen(seen)
    finally:
        if len(messages) > 1:
            buttons = [
                {"text": f"{number} →", "url": url}
                for number, message in enumerate(messages[1:], 2)
                if (url := message_link(message))
            ]
            if buttons:
                try:
                    time.sleep(1.1)
                    telegram_request("editMessageReplyMarkup", {
                        "chat_id": CHAT_ID,
                        "message_id": messages[0]["message_id"],
                        "reply_markup": {"inline_keyboard": [buttons]},
                    })
                except RuntimeError as error:
                    print(f"Pages published without jump links: {error}")


def scheduled_slot(now):
    utc_hour = 10 if now.dst() else 11
    return f"20 {utc_hour} * * *"


def fresh_jobs(entries, seen):
    def identity(item):
        return tuple(sorted(re.findall(r"\w+", item["title"].casefold())))

    published_titles = {identity(item) for key, item in entries if key in seen}
    result = []
    for key, item in entries:
        title = identity(item)
        if title not in published_titles:
            result.append((key, item))
            published_titles.add(title)
    return result


def main():
    now = datetime.now(LONDON)
    preview = "--preview" in sys.argv
    event = os.environ.get("GITHUB_EVENT_NAME")
    if not preview and event == "schedule":
        if os.environ.get("DIGEST_CRON") != scheduled_slot(now) or (now.hour, now.minute) < (11, 20):
            print(f"Skipping schedule outside the selected London slot ({now:%H:%M %Z})")
            return 0
    github_run = event in {"schedule", "workflow_dispatch"}
    if not preview and not github_run and not (8 <= now.hour < 9):
        print(f"Not publishing: London time is {now:%H:%M}")
        return 0
    if not preview and (not BOT_TOKEN or not CHAT_ID):
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required")

    try:
        with open(SEEN_PATH, encoding="utf-8") as file:
            seen = set(json.load(file))
    except FileNotFoundError:
        seen = set()
    fresh = fresh_jobs(collect(), seen)
    pages = digest_pages(fresh, now)
    if preview:
        print(f"Preview: {len(fresh)} candidate(s), {len(pages)} page(s)")
        for text, _ in pages:
            text = re.sub(r'<a href="([^"]+)">[^<]+</a>', r"\1", text)
            print(f"\n{plain_text(text)}")
        return 0
    if not pages:
        telegram(f"<b>{DIGEST_TITLE}</b>\n\nСьогодні нових відповідних вакансій не знайдено.")
        print("No new suitable vacancies found; published status message")
        return 0

    publish_pages(pages, seen)
    print(f"Published {sum(len(keys) for _, keys in pages)} vacancies across {len(pages)} page(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
