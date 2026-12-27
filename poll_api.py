import json
import os
import sys
from datetime import datetime, timezone, timedelta
import requests
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
NOTIFIED_FILE = "notified_ids.json"
SCRUTINY_FILE = "scrutiny_ids.json"
IST = timezone(timedelta(hours=5, minutes=30))

BASE_URL = "https://vtuapi.internyet.in/api/v2/internships"
FILTERS = [
    ("Stipend", "Remote"),
    ("Stipend", "Hybrid"),
    ("Stipend", "Onsite"),
    ("Free", "Remote"),
    ("Free", "Hybrid"),
    ("Free", "Onsite"),
]


def load_id_set(filepath):
    if not os.path.exists(filepath):
        return set()
    with open(filepath, "r", encoding="utf-8") as f:
        return set(json.load(f))


def save_id_set(filepath, ids_set):
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(sorted(ids_set), f, indent=2)


def send_telegram(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    resp = requests.post(
        url,
        json={"chat_id": TELEGRAM_CHAT_ID, "text": text, "disable_web_page_preview": True},
        timeout=20,
    )
    resp.raise_for_status()


def fetch_listings(itype, mode):
    params = {
        "page": 1,
        "city_id": 224,
        "internship_type": itype,
        "internship_mode": mode,
    }
    resp = requests.get(BASE_URL, params=params, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    return data.get("data", data.get("internships", []))


def format_alert(tag, item, itype, mode, extra_line=None):
    job_id = item.get("id")
    slug = item.get("slug") or job_id
    company_obj = item.get("company") or {}
    title = item.get("title") or item.get("internship_title") or "Untitled"
    company = item.get("company_name") or company_obj.get("name") or "Unknown Company"
    stipend = item.get("stipend") or item.get("stipend_amount")
    duration = item.get("duration") or item.get("internship_duration") or "Not specified"
    address = item.get("address") or item.get("location") or company_obj.get("address") or ""

    is_scrutiny = bool(company_obj.get("is_under_scrutiny", False))
    status_label = (company_obj.get("status") or {}).get("label", "")
    scrutiny_text = f"Under Scrutiny ({status_label})" if is_scrutiny else "Cleared / Open"

    lines = [
        f"[{tag}] {title}",
        f"Company: {company}",
        f"Type: {itype}" + (f" ({stipend})" if stipend else ""),
        f"Mode: {mode}",
        f"Duration: {duration}",
        f"Scrutiny Status: {scrutiny_text}",
    ]
    if extra_line:
        lines.append(extra_line)
    if mode in ("Hybrid", "Onsite") and address:
        lines.append(f"Location: {address}")
    lines.append(f"Link: https://vtu.internyet.in/internships/{slug}")
    return "\n".join(lines)


def main():
    if "--test-alert" in sys.argv:
        send_telegram("[TEST ALERT] Your VTU Internyet bot is connected!")
        print("Test alert sent successfully.")
        return

    seed_mode = "--seed" in sys.argv
    notified = load_id_set(NOTIFIED_FILE)
    under_scrutiny = load_id_set(SCRUTINY_FILE)
    seen_this_run = set()
    alerts_sent = 0
    total_scanned = 0
    now_ist = datetime.now(IST).strftime("%Y-%m-%d %I:%M %p IST")

    for itype, mode in FILTERS:
        listings = fetch_listings(itype, mode)
        for item in listings:
            job_id = item.get("id")
            if not job_id or job_id in seen_this_run:
                continue
            seen_this_run.add(job_id)
            total_scanned += 1

            if (item.get("fee") or 0) > 0 or str(item.get("internship_type", "")).lower() == "paid":
                continue

            company_obj = item.get("company") or {}
            is_scrutiny = bool(company_obj.get("is_under_scrutiny", False))

            if seed_mode:
                notified.add(job_id)
                if is_scrutiny:
                    under_scrutiny.add(job_id)
                continue

            # 1. Check if a previously under-scrutiny internship just came out of scrutiny
            if job_id in under_scrutiny and not is_scrutiny:
                msg = format_alert(
                    "OUT OF SCRUTINY",
                    item,
                    itype,
                    mode,
                    extra_line=f"Came Out of Scrutiny: {now_ist}",
                )
                send_telegram(msg)
                under_scrutiny.discard(job_id)
                notified.add(job_id)
                save_id_set(SCRUTINY_FILE, under_scrutiny)
                save_id_set(NOTIFIED_FILE, notified)
                alerts_sent += 1
                continue

            # Track currently under-scrutiny listings
            if is_scrutiny:
                under_scrutiny.add(job_id)

            # 2. Check for brand-new internships
            if job_id not in notified:
                msg = format_alert("NEW", item, itype, mode)
                send_telegram(msg)
                notified.add(job_id)
                save_id_set(NOTIFIED_FILE, notified)
                alerts_sent += 1

    save_id_set(SCRUTINY_FILE, under_scrutiny)

    if seed_mode:
        save_id_set(NOTIFIED_FILE, notified)
        print(f"Seeded {len(notified)} internships ({len(under_scrutiny)} currently under scrutiny).")
    elif alerts_sent == 0:
        send_telegram(
            f"[CHECKED] {now_ist} — All 6 Bengaluru Urban filters checked ({total_scanned} scanned). No new internships or scrutiny clearances."
        )
        print("No updates found. Heartbeat sent.")
    else:
        print(f"Sent {alerts_sent} alert(s).")


if __name__ == "__main__":
    main()