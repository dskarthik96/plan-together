# Plan Together

Picking a time for dinner shouldn't take forty messages. Plan Together turns three suggested times into one shareable poll. Guests vote without creating accounts, and the organizer confirms a time once there's enough information.

## Try it locally

```sh
git clone https://github.com/dskarthik96/plan-together.git
cd plan-together
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m flask --app app run
```

Open <http://127.0.0.1:5000>. Create a plan, then open its link in a private window to try the guest experience. Keep the original window open to confirm the result as organizer. To invite people on other devices, run the app on a host they can reach. The local Flask development server is for testing.

## How decisions work

Each person can mark a slot as **Works**, **Can make it**, or **Can’t**. The app ranks options by total possible attendees, then by firm yes votes, then by the earliest time. It shows all three counts so the organizer can choose differently if needed. Budget is informational. Dates and times use the timezone label the organizer enters.

A browser session identifies the organizer and each guest. A guest can update their reply from the same browser. Confirmation closes voting. Replies and the final choice are stored in SQLite. Poll links are intended for the invited group. Anyone who receives one can open the poll and vote.

## What I want to learn

The first question is whether a small group gets to a confirmed plan with fewer follow-up messages. For the first few real events, compare time to confirmation and the number of reminders with how each organizer normally plans. If people miss out repeatedly, test ways to surface that trade-off before changing the ranking.

## Repository

- `app.py` contains the Flask routes, SQLite storage, and availability ranking.
- `templates/` and `static/` contain the interface.
- `tests/` covers creating a poll, guest votes and edits, ranking, and organizer confirmation.

Run `python -m unittest discover -s tests -v` locally. GitHub Actions runs the same command.
