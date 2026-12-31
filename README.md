# Plan Together

Create a group scheduling poll, share one link and confirm a time. Friends can vote without an account. The app uses Python, Flask and SQLite.

[See screenshots](#screenshots) · [Run locally](#try-it-locally) · [Host your own](#host-it-at-a-public-url)

**Live demo:** [plan-together.onrender.com](https://plan-together.onrender.com/) runs on Render’s free tier. The first request after inactivity may take about a minute. Polls and outing history use temporary SQLite storage and can be lost after a restart or redeploy.

I built Plan Together for the point in a group chat when everyone wants to meet, but no one has settled on a time. For a dinner with friends, I want to put three options in one link, see who can make each one, and confirm a date without reading back through the chat.

## Why I built it

A chat thread is great for throwing out ideas. It gets harder to use once replies are scattered across messages, someone changes their availability, or a “maybe” needs to be counted differently from a firm yes. As the organizer, I still have to tally the replies and tell everyone which option we picked.

A calendar invite is useful once I have a date. A scheduling poll helps collect votes, but I wanted the same place to capture the restaurant and approximate budget, confirm what we chose, and keep a record of where we actually went. Those steps matter to me because I want to look back at the outings we made happen, as well as get the next one on the calendar.

## How I tailored it to my group

- **Three options and one link.** I can drop a short list of times into the group chat. Friends open it on their phones and vote without signing up. Returning guests can see their saved reply.
- **Room for a flexible answer.** Each friend marks every slot as **Works**, **Can make it**, or **Can’t**. Options rank by the number who could attend, then by firm yes votes, then by the earliest time. The suggested time summarizes the best upcoming option based on these rules. I can confirm whichever slot makes sense for the group.
- **Enough context to decide.** A plan can include a restaurant or venue and an approximate per-person budget. The organizer selects a timezone such as **Asia/Tokyo**, and only future times can be proposed. A venue search opens in Google Maps from the form and from the poll.
- **A record of what happened.** After a confirmed outing, I mark who attended, save private notes, and look back at places we visited and how often we went. Attendance estimates start after three recorded outcomes for a guest and use `(attended + 1) / (recorded + 2)`. Unknown outcomes are excluded. The estimate describes past turnout with a small adjustment for limited data.

## Use it with friends

1. Open the app and create a plan with three different times.
2. Copy the poll link into the group chat. Anyone with that link can view the poll and vote until you confirm a time.
3. Use **Edit poll** from the organizer’s browser to update an open poll. Changing a proposed time or timezone clears replies so guests can vote on the new options. Confirm a time from the browser where you created the plan. Friends can reopen the same link to see the result.
4. After the outing, record attendance on the confirmed plan page. Open **Organizer dashboard** to see your attendance and venue history.

The app uses browser cookies to recognize organizers and guests. Keep the same browser and site URL for organizer access. Friends should use the same browser across polls if they want their past attendance to be linked. Clearing cookies or switching browser profiles loses access to the previous identity. The dashboard only shows plans created by the current browser identity.

## Screenshots

These screenshots use a sample ramen outing and fictional replies.

### Create and share a poll

Set three future times and add a budget or venue if they help friends decide. The venue preview opens a Google Maps search. Share the poll URL that appears after you create it.

![Create poll form with three suggested dates, a Tokyo timezone, budget, and Google Maps preview](docs/screenshots/create-poll.jpg)

### Pick a time from the replies

Friends can mark each slot as **Works**, **Can make it**, or **Can’t**. The suggested time explains how many people could come and how many gave a firm yes. The organizer can confirm another option.

![Availability results with the suggested time, vote totals, and organizer confirmation controls](docs/screenshots/poll-results.jpg)

### Reopen polls and log the outing

Return to the homepage in the same browser and choose **View results** under **Your polls**. The organizer dashboard lists open polls and confirmed outings, along with private notes and a history of places visited.

![Organizer dashboard showing open polls, attendance outlook, venue history, and a sample outing note](docs/screenshots/organizer-dashboard.jpg)

## When I’d use each tool

| Tool | When it fits |
| --- | --- |
| Group chat | We already know each other’s schedules and one quick check will settle the plan. |
| [Doodle Group Poll](https://doodle.com/en/product/polls/) | I need a general-purpose poll with event details and guest voting without an account. |
| [Rallly](https://rallly.co/) | I want a standalone scheduling poll. Guests can vote without an account, and an organizer account can help manage polls across devices. |
| [When2meet](https://www.when2meet.com/) | We need to find overlapping availability across a wider calendar window before choosing specific times. |
| Plan Together | The same friends meet repeatedly, I can shortlist three times, and I want to remember where we went, who came, and what to do next time. |

My working hypothesis is that the outing record gives a recurring friend group a reason to return. Sharing a link and voting without an account are already common. The question is whether having the decision, venue, and recap together helps me plan the next outing.

## What I’ll test next

1. **Try three real outings with one recurring group.** For each, log the time from the first invite to confirmation, the number of reminders, and the share of invited friends who replied. Compare that with a few recent plans organized in chat or with the group’s usual poll tool.
2. **Check whether the outing history gets reused.** After each event, spend under a minute recording turnout and one note. Before the next outing, see whether the group actually uses a previous venue, turnout record, or note to make a decision.
3. **Make history recoverable before relying on it.** The free demo’s storage can reset and organizer access is tied to one browser. If the group uses the history, prioritize durable storage and organizer recovery before expanding attendance estimates. Keep participation account-free while testing whether these changes help.
4. **Let the results guide the scope.** If scheduling is faster but nobody revisits the history, keep the app focused on fast dinner polls. If people return for the outing record, test a group history that the organizer can choose to share.

## Try it locally

```sh
git clone https://github.com/dskarthik96/plan-together.git
cd plan-together
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m flask --app app run
```

Open <http://127.0.0.1:5000>. Create a plan in your normal browser window and open its poll link in a private window to test voting as a guest. Use the original window to confirm.

## Host it at a public URL

### Stable hosting on Render

Render is one way to give friends an HTTPS address that works when your laptop is off. The app uses SQLite, so choose a **paid web service with a persistent disk** and run a single instance. Each person can use the hosted app to organize their own polls.

1. In Render, create a **Web Service** and connect this repository and the `main` branch. If you're hosting your own copy, connect your fork.
2. Choose the Python runtime and enter these commands.

   | Render setting | Value |
   | --- | --- |
   | Build command | `python -m pip install -r requirements.txt gunicorn` |
   | Start command | `gunicorn --bind "0.0.0.0:$PORT" 'app:create_app()'` |

3. Attach a persistent disk and mount it at `/var/data`. Set these environment variables before deploying.

   | Variable | Value |
   | --- | --- |
   | `PLAN_DATABASE` | `/var/data/plans.sqlite3` |
   | `PLAN_HTTPS` | `1` |
   | `PLAN_SECRET` | A long random value that stays the same across restarts and deploys |

   Generate the secret with `python3 -c 'import secrets; print(secrets.token_hex(32))'` and paste it into Render’s environment settings. Changing it invalidates existing browser sessions, including organizer access.

4. Deploy and open the service’s HTTPS URL. Create a test poll there, open its link on a phone or in a private window, submit a vote, and confirm from the original window. After a restart or redeploy, reopen the poll and check that the result and organizer access persist.
5. Share the **poll link** to invite friends to vote. Share the **app homepage** with someone who wants to create their own poll.

The same setup works on another Python host with HTTPS, a production WSGI server, and a writable persistent volume. Keep regular backups of the SQLite database if the outing history matters to you.

[Render Flask deployment guide](https://render.com/docs/deploy-flask) · [Render persistent disks](https://render.com/docs/disks)

### Temporary link for a quick demo

Install `cloudflared`. First start the app in an activated virtual environment.

```sh
PLAN_HTTPS=1 python -m flask --app app run --host 127.0.0.1 --port 5050
```

In a second terminal, start the tunnel.

```sh
cloudflared tunnel --url http://127.0.0.1:5050
```

Open the generated HTTPS URL yourself and create the poll there so your organizer cookie belongs to the same host your friends visit. The URL depends on your machine and both processes staying online, and a new tunnel can give you a different URL.

[Cloudflare Quick Tunnels guide](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

## Development

`app.py` contains the Flask routes, SQLite storage, and availability ranking. The interface lives in `templates/` and `static/`.

Run `python -m unittest discover -s tests -v` locally. GitHub Actions runs the same command.
