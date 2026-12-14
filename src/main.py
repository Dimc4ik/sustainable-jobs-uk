import hashlib
import html
import os
import json
import sys
import time
import warnings
from datetime import datetime
from zoneinfo import ZoneInfo

import feedparser
import requests
from bs4 import BeautifulSoup, MarkupResemblesLocatorWarning

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
SEEN_PATH = os.environ.get("SEEN_PATH", "seen.json")
LONDON = ZoneInfo("Europe/London")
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


def collect():
    items = {}
    for source in (collect_greenjobs, collect_isep):
        try:
            entries = source()
        except requests.RequestException as error:
            print(f"Source unavailable: {source.__name__}: {error}")
            continue
        for item in entries:
            key = hashlib.sha256((item["title"].lower() + item["link"]).encode()).hexdigest()
            items[key] = item
    return list(items.items())[:20]


def telegram(text):
    payload = {"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    for attempt in range(1, 4):
        try:
            response = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage", json=payload, timeout=30)
            if not response.ok:
                print(f"Telegram API error {response.status_code}: {response.text}")
            response.raise_for_status()
            return
        except requests.RequestException as error:
            if attempt == 3:
                raise
            print(f"Telegram connection attempt {attempt} failed: {error}; retrying")
            time.sleep(attempt * 5)


def main():
    now = datetime.now(LONDON)
    preview = "--preview" in sys.argv
    manual_run = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    if not preview and not manual_run and not (8 <= now.hour < 9):
        print(f"Not publishing: London time is {now:%H:%M}")
        return 0
    if not preview and (not BOT_TOKEN or not CHAT_ID):
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required")

    try:
        with open(SEEN_PATH, encoding="utf-8") as file:
            seen = set(json.load(file))
    except FileNotFoundError:
        seen = set()
    fresh = []
    for key, item in collect():
        if key not in seen:
            fresh.append((key, item))
    if preview:
        print(f"Preview: {len(fresh)} candidate(s)")
        for index, (_, item) in enumerate(fresh[:20], 1):
            print(f"\n{index}. {item['title']}\n   {item['link']}\n   {item['summary'][:300]}")
        return 0
    if not fresh:
        telegram("🌱 <b>Вакансії у сфері сталого розвитку — UK</b>\n\nСьогодні нових відповідних вакансій не знайдено. Наступна перевірка — завтра о 08:00 за UK.")
        print("No new suitable vacancies found; published status message")
        return 0

    lines = ["🌱 <b>Вакансії у сфері сталого розвитку — UK</b>", f"🗓 {now:%d.%m.%Y}  •  Для початківців", ""]
    selected = []
    for index, (key, item) in enumerate(fresh[:6], 1):
        title = item["title"][:115].rstrip(" .")
        summary = item["summary"]
        if summary.lower().startswith(title.lower()):
            summary = summary[len(title):].strip(" -:.")
        summary = summary[:180].rstrip(" .")
        meta = f"🎓 Entry-level / Junior  •  📍 {html.escape(item.get('location') or 'UK')}"
        block = [f"<b>{index}. {html.escape(title)}</b>", meta]
        if item.get("employer"):
            block.append(f"🏢 {html.escape(item['employer'])}")
        if item.get("salary"):
            block.append(f"💷 {html.escape(item['salary'])}")
        if summary:
            block.append(html.escape(summary))
        block += [f"🔗 <a href=\"{html.escape(item['link'], quote=True)}\">Відкрити вакансію</a>", "────────────", ""]
        if len("\n".join(lines + block)) > 4000:
            break
        lines += block
        selected.append(key)
    message = "\n".join(lines)
    telegram(message)
    seen.update(selected)
    with open(SEEN_PATH, "w", encoding="utf-8") as file:
        json.dump(sorted(seen), file)
    print(f"Published {len(selected)} vacancies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
