# Schoology API Client: FAQ

Quick answers to common questions. For step-by-step help, see the [User Guide](USER_GUIDE.md). For how the app
works inside, see [How It Was Built](HOW_IT_WAS_BUILT.md).

**Sections:** [The basics](#the-basics) · [Setup](#setup) · [Requests and collections](#requests-and-collections) ·
[Environments and keys](#environments-and-keys) · [Bulk Runner](#bulk-runner) ·
[Tester and Cleaner](#tester-and-cleaner) · [Safety and privacy](#safety-and-privacy) ·
[Sharing and updates](#sharing-and-updates) · [Errors](#errors) · [The code](#the-code)

---

## The basics

**What is this app?**
A Postman replacement built for Schoology T2 support. It sends Schoology and OneRoster (1.1 and 1.2) API
requests, runs them in bulk from a CSV, and helps write up tickets.

**Do I still need Postman?**
For Schoology and OneRoster work, no ([full comparison](POSTMAN_COMPARISON.md)). You can create, edit, send
and share requests in the app. Postman is only useful for exporting old collections you want to bring in.

**Is it a website? Where is it hosted?**
Nowhere. It runs on your own computer and opens in your browser at `http://127.0.0.1`. Nobody else can reach
it.

**Does it work on Windows and Mac?**
Yes, both.

**How do I stop it?**
Click the red ⏻ at the top right. Closing the browser tab alone leaves it running in the background.

---

## Setup

**Do I need to install anything?**
Python 3.10 or newer, and git (GitHub Desktop includes git). The launcher sets up everything else the
first time.

**Should I download the ZIP from GitHub?**
No. Clone it with GitHub Desktop or `gh repo clone`. A ZIP can't get updates or share requests, and on a Mac
it triggers the "Apple could not verify" warning.

**My Mac says "Apple could not verify…". Is it safe?**
Yes, it's the app's own launcher. Click **Done**, then **System Settings → Privacy & Security → Open
Anyway**. You only do this once.

**It says it can't find Python.**
Install Python 3.10 or newer from your company's software portal or python.org. On Windows, tick **"Add
python.exe to PATH"**. Then double-click the launcher again.

**"Installing components failed".**
Usually the company network or proxy is blocking the download. Try again off the VPN, or ask the app
admin.

**I don't have access to the repo.**
Ask the repo owner to add your work GitHub account.

---

## Requests and collections

**Can I make a new request without Postman?**
Yes. On the left, click **⋯** next to a collection or folder, then **Add request**. Or right-click a request
and pick **Duplicate**. See the User Guide, section 7.

**How do I add a whole new collection?**
Click the **New collection** icon (top of the left side). Or click the **Import** icon to bring in a Postman
export. Then run the **Collection Cleaner** and **Collection Tester** on it, and share it. No code changes are
needed.

**What are the `{{things}}` in the URL?**
Variables. `{{user_id}}` is filled in from your environment, a CSV column, or a value you type. An orange
warning shows which ones still need a value.

**Do I set up sign-in (OAuth) on every request?**
No. Sign-in is set once on the collection (**⋯ → Variables, auth & description**), and every request in it
uses it. The keys themselves come from your environment.

**How do I get every page of a OneRoster list?**
Turn on **All pages** next to Send.

**What does "Changes data!" mean in a description?**
The request can create, edit or delete something. Test it on one record first. The Collection Tester never
sends these.

**A request file won't load.**
The app says which file. Usually there's a typo in it. Fix the typo, or discard the change in GitHub Desktop.
The other files still load.

**I deleted a request by mistake.**
If you haven't pushed it yet, discard the change in GitHub Desktop. Otherwise, it's in
`SchoologyAPIClient/trash` on your computer.

**Can I edit a request file by hand or on GitHub?**
Yes. Each request is a small JSON file in `collections/`. Only `name`, `method` and `url` are required.

---

## Environments and keys

**What's an environment?**
The values for one district or SIS connection: the base URL, keys and ids. Pick it at the top right before
sending.

**Where do I get the keys?**
- **Schoology:** `https://<district>.schoology.com/api` (consumer key and secret).
- **OneRoster:** the district's SIS connection setup (base URL, token URL, client id and secret).

**Are environments shared with the team?**
No. They stay on your computer, encrypted. Each person makes their own.

**Can I copy one for another district?**
Yes. On the Environments tab, use **⋮ → Duplicate**, then change the values.

**Can I give my environment to a teammate?**
**⋮ → Export for Postman** makes a file they can **Import**. That file has the keys in plain text, so never
commit it. Send it only in a way your company approves, and delete it afterwards.

**How do I check the keys work?**
Click **Test connection** on the Environments tab. The signal icon above the list tests every environment at
once.

**Where are my keys stored?**
In the Mac Keychain or Windows Credential Manager (entries named *Schoology API Client*), not in a file.

---

## Bulk Runner

**What should my CSV look like?**
One column per variable, with the variable's name as the header. A `user_id` column fills `{{user_id}}`.
Each row runs once.

**Can it change data in bulk?**
Yes, with POST, PUT or DELETE requests. It asks you to confirm first. Always try 1 or 2 rows before the full
file.

**I'm getting a lot of 429s.**
The API is asking you to slow down. Raise **Delay between calls**, and leave **Retry when rate-limited (429)**
on.

**Where are my results?**
**Bulk Runner → Saved runs**. You can download any run as a CSV for Excel.

---

## Tester and Cleaner

**Will the Collection Tester change any data?**
No. It only sends GET requests. Anything that could change data shows as **Not sent**.

**Why is a request "Not sent"?**
It could change data, or your environment is missing a value it needs. The message says which.

**Why "Check" with a 404?**
The request worked, but that id doesn't exist in this district. Try a real id from the district.

**Why "Broken" with a 401?**
The keys were refused. Check them with **Test connection**. After 3 refused sign-ins in a row, the tester
stops so the account isn't locked out.

**What does the Collection Cleaner change?**
Only ids and server addresses typed straight into URLs, like `building/12345678`, which becomes
`building/{{school_id}}`. You see each change first and can untick any of them.

---

## Safety and privacy

**Can my keys end up on GitHub?**
No. Keys live in your environment and keychain, never in request files. The app refuses to share a request
with a real key in it, and GitHub's automatic check fails if one gets through.

**Does student data go to GitHub?**
No. Responses, results, environments and recent lookups stay on your computer, encrypted. Keep district
names and student ids out of request names and descriptions too.

**Why can I see names and emails in responses?**
For internal tickets. A red line under the response tells you when personal data is showing. To hide it by
default: **Settings (⚙) → Personal data**.

**How do I delete personal data from my computer?**
**Settings (⚙) → See and delete personal data on this computer**.

**Does the AI Assistant send data to an outside service?**
No. It runs on your computer with Ollama. It can only read data unless you turn on "Allow AI to change
data".

**Is "Copy for ticket" safe to paste?**
Keys and secrets are always hidden in it. Personal data is included unless you've turned it off in
Settings.

---

## Sharing and updates

**How do I share a request I made?**
Save it, then in GitHub Desktop click **Commit to main** and **Push origin**.

**How do I get my teammates' requests?**
In GitHub Desktop, click **Fetch origin** and then **Pull origin**. In the app, click ↻ (**Reload from disk**).

**How do I update the app?**
Click the green **Update available** button when it appears, then **Update now** and **Restart now**. Or
**Settings (⚙) → Check for updates**.

**How do I know which version I have?**
The top left shows it, e.g. **v1.2.1**, along with when your copy last got new code.

**I don't see the Update button.**
It only appears when there's something new. It also needs a git copy, not a ZIP.

---

## Errors

| You see | What it usually means |
| --- | --- |
| **401 Unauthorized** | Wrong or expired keys. Check the environment and click **Test connection** |
| **403 Forbidden** | The keys work but aren't allowed to make this call |
| **404 Not Found** | The id doesn't exist in this district, or the URL is wrong |
| **429 Too Many Requests** | Too fast. Wait, or raise the delay in the Bulk Runner |
| **5xx** | A problem on the API's side. Try again later |
| **SSL or certificate error** | On the company network, turn on **Settings (⚙) → Use system certificates**, then restart |
| **Orange variable warning** | A `{{variable}}` has no value. Add it to the environment or type it in |
| **Push says "Invalid username or token"** | Sign in again in GitHub Desktop (**Settings → Accounts**) or run `gh auth login` |
| **Push says 403** | Ask the repo owner for Write access |
| **Error mentions SAML or SSO** | On github.com: profile → **Settings → Applications**, then **Grant** next to the org |

The 💡 line under a response explains the error and what to try.

---

## The code

**Who built it and who maintains it?**
See `__author__` in `restclient/__init__.py`.

**I want to change the code. What should I know?**
Read [How It Was Built](HOW_IT_WAS_BUILT.md) first. Before sharing a change:
1. Raise `__version__` in `restclient/__init__.py`.
2. Run the tests.
3. Update the docs if what people see has changed.

**Does adding requests or collections change the version?**
No. Only code changes do.

**How do I run the tests?**
`.venv\Scripts\python -m pytest -q` on Windows, or `.venv/bin/python -m pytest -q` on a Mac.
