import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
import requests
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
BASE_DIR = Path(__file__).resolve().parent
NOTIFIED_FILE = BASE_DIR / "notified_ids.json"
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


def load_notified():
    if not os.path.exists(NOTIFIED_FILE):
        return set()
    with open(NOTIFIED_FILE, "r", encoding="utf-8") as f:
        try:
            values = json.load(f)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"{NOTIFIED_FILE} contains invalid JSON") from exc
        if not isinstance(values, list):
            raise RuntimeError(f"{NOTIFIED_FILE} must contain a JSON array")
        return {str(value) for value in values}


def save_notified(ids_set):
    temp_file = NOTIFIED_FILE.with_suffix(".json.tmp")
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(sorted(ids_set, key=str), f, indent=2)
        f.write("\n")
    temp_file.replace(NOTIFIED_FILE)


def require_telegram_config():
    missing = [
        name
        for name, value in (
            ("TELEGRAM_BOT_TOKEN", TELEGRAM_BOT_TOKEN),
            ("TELEGRAM_CHAT_ID", TELEGRAM_CHAT_ID),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(
            "Missing required environment variable(s): " + ", ".join(missing)
        )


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


def main():
    require_telegram_config()

    if "--test-alert" in sys.argv:
        send_telegram("[TEST ALERT] Your VTU Internyet bot is connected!")
        print("Test alert sent successfully.")
        return

    seed_mode = "--seed" in sys.argv
    notified = load_notified()
    seen_this_run = set()
    new_count = 0
    total_scanned = 0

    for itype, mode in FILTERS:
        listings = fetch_listings(itype, mode)
        for item in listings:
            raw_job_id = item.get("id")
            if not raw_job_id:
                continue
            job_id = str(raw_job_id)
            if job_id in seen_this_run:
                continue
            seen_this_run.add(job_id)
            total_scanned += 1

            # Skip fee-based listings
            if (item.get("fee") or 0) > 0 or str(item.get("internship_type", "")).lower() == "paid":
                continue

            if job_id in notified:
                continue

            if seed_mode:
                notified.add(job_id)
                new_count += 1
                continue

            title = item.get("title") or item.get("internship_title") or "Untitled"
            company = item.get("company_name") or (item.get("company") or {}).get("name") or "Unknown Company"
            stipend = item.get("stipend") or item.get("stipend_amount")
            address = item.get("address") or item.get("location") or (item.get("company") or {}).get("address") or ""

            lines = [
                f"[NEW] {title}",
                f"Company: {company}",
                f"Type: {itype}" + (f" ({stipend})" if stipend else ""),
                f"Mode: {mode}",
            ]
            if mode in ("Hybrid", "Onsite") and address:
                lines.append(f"Location: {address}")
            lines.append(f"Link: https://vtu.internyet.in/internships/{job_id}")

            send_telegram("\n".join(lines))
            notified.add(job_id)
            save_notified(notified)
            new_count += 1

    if seed_mode:
        save_notified(notified)
        print(f"Seeded {new_count} existing internships into {NOTIFIED_FILE}.")
    elif new_count == 0:
        now_ist = datetime.now(IST).strftime("%Y-%m-%d %I:%M %p IST")
        send_telegram(
            f"[CHECKED] {now_ist} — All 6 Bengaluru Urban filters checked ({total_scanned} scanned). No new internships found."
        )
        print("No new internships found. Heartbeat sent.")
    else:
        print(f"Sent {new_count} new internship alert(s).")


if __name__ == "__main__":
    main()