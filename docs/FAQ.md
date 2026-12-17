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
No. Each district connection has **How it signs in** (OAuth 2.0 or OAuth 1.0), set when you add it, or on the
Environments tab. It wins over whatever the collection or an imported request says. A token / auth URL in
the SIS connector means OAuth 2.0.

**The collection uses a Bearer token. Where does the token come from?**
In Postman, a "get token" request had a script that saved the token for the other requests. The app does that
for you: collection **⋯ → Variables, auth & description → Auth**, set **Get the token from** to that request
(e.g. *Get token*), then **Save**. Every request now sends it first and uses its token, and gets a new one when
it runs out. Nothing to paste. Collections imported from Postman with such a script are set up this way already.
If it says the response has no token, send the token request once, see where the token is (e.g. `data.token`)
and type that in **Token field**.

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
One district's values for one collection: its `domain`, keys and ids. In the case window it's called a
**district connection**, e.g. *Springfield USD · OneRoster*.

**Isn't OneRoster or eSchoolPLUS the "district"?**
No. They're collections (systems). When you add a district connection you pick the district *and* the
collection, and the form asks for every `{{variable}}` that collection's requests use. So
`{{domain}}/ims/oneroster/rostering/v1p2/terms/{{sourcedId_term}}` is filled from it with no typing in the
request. Your own connections are listed first; the example environments (marked *example*) last.

**Do I make a new environment for every case?**
No. Add each district connection once and reuse it for every case with that district. Done it before: just
pick it. New district or new collection: **Add a district connection**.

**Can I hide environments I don't use from the case list?**
Yes. Pick one and click **Hide this one**, or on the Environments tab use **⋮ → Hide from the case list**.
It's only for you and nothing is deleted. **Show hidden** brings them back.

**Same district and collection, but I need different keys.**
Pick it, then **Another set of keys**. It copies the other values and asks only for the new keys.

**Can I skip the case #?**
Yes, click **Skip: quick request** at the top right of the case window. Lookups and tickets just won't have
a case label. Click **Quick request** in the top bar to start a case later.

**Do my districts and keys go to my teammates?**
No. They're only on your computer. Each person adds a district connection the first time they work on
it.

**Do I have to save a request to send it?**
No. **Send** uses what's on the screen. Saving only keeps it and lets you share it.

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
Not from your environment. Environments stay on your computer, encrypted, with the keys in the keychain.
Keys only reach GitHub if someone types one straight into a request or collection instead of a
`{{variable}}`. The app stops that by itself:
1. **Save** refuses and offers **Move to my environment**.
2. **Import** from Postman swaps any keys in the file for `{{variables}}`.
3. **Opening the app** (or clicking ↻) swaps any key found in the shared request files for a `{{variable}}`
   and tells you which ones.
4. **Commit** (GitHub Desktop or Terminal) does the same swap to the files being committed, so the key is
   never sent.
5. GitHub's automatic check is the last line. It only fails for a key inside a request's body text.

The swapped keys are not kept anywhere. Put your own in your district connection.

**Save says "Not saved: a key is typed into this request".**
Click **Move to my environment**. The key goes into the environment picked at the top right, and the
request gets a `{{variable}}` instead. Then click **Save** again. A key typed inside the body text has to be
changed by hand.

**My commit says "STOP: NOT COMMITTED".**
A request file has a real key in it. Open each request it lists, click **Save**, then **Move to my
environment**, and commit again.

**Will the Collection Cleaner fix keys?**
No. It only changes ids and server addresses in URLs. Keys are fixed with **Save → Move to my environment**.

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
| **404 Not Found** | On a OneRoster request the app checks why and the 💡 line says which it is: the connection's address is wrong (click **Use this address** to fix it), the id isn't in this district (it names the id), or the SIS doesn't have that list. A 404 is never the sign-in: a wrong key gives 401. |
| **429 Too Many Requests** | Too fast. Wait, or raise the delay in the Bulk Runner |
| **5xx** | A problem on the API's side. Try again later |
| **SSL or certificate error** | On the company network, turn on **Settings (⚙) → Use system certificates**, then restart |
| **"wants a scope"** | The app tries the standard OneRoster scopes for you. If the district uses its own, add a variable `scope` with it to your district connection (Environments tab) |
| **Bearer: the token is empty** | Set **Get the token from** on the collection's Auth tab (see *Bearer token* above) |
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
