"""Manual/cron entry for the reminder pass — same function the app loop runs.

    python scripts/send_reminders.py

A forced pass (reminders.run_once(force=True), 29.11.2026): it sends both
kinds whatever the hour, where the app's hourly loop keeps the owner's hours
(nothing from 21:00 to 08:00, the membership mails from 09:00, tomorrow's
termini from 17:00). Safe to run any number of times: sends are
claim-idempotent per occasion.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from qmt import reminders  # noqa: E402

if __name__ == "__main__":
    print(reminders.run_once(force=True))
