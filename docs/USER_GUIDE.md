# Schoology API Client: User Guide

How to use the app day to day. No coding needed.

Quick answers: [FAQ.md](FAQ.md). How the app works inside: [HOW_IT_WAS_BUILT.md](HOW_IT_WAS_BUILT.md).

---

## 1. First-time setup

First, ask the repo owner to add your **work** GitHub account to the repo.

Then set up git one of two ways: **GitHub Desktop** (clicks) or the **GitHub CLI** on a Mac (Terminal).

### With GitHub Desktop
1. Install **GitHub Desktop** (desktop.github.com). It includes git.
2. Open GitHub Desktop and sign in with your **work** GitHub account.
3. Click **File → Clone repository**, pick the app's repo, then click **Clone**.

### With the GitHub CLI (Mac, Terminal)
Open **Terminal** (⌘ Space, type *Terminal*, press Enter) and run each command one at a time.

**1. Install git.** Run:
```
git --version
```
If it prints a version, git is installed. If a box pops up, click **Install** and wait for it to finish.

**2. Download the GitHub CLI.** Go to **cli.github.com** and click **Download for Mac**. In Finder, open
**Downloads** and double-click the zip to unzip it. You get a folder like `gh_2.xx.x_macOS_universal`.

**3. Put `gh` in its own folder** so Terminal can find it:
```
mkdir -p ~/bin
cp ~/Downloads/gh_*_macOS_*/bin/gh ~/bin/
echo 'export PATH="$HOME/bin:$PATH"' >> ~/.zshrc
source ~/.zshrc
gh --version
```
The last command prints the version. If macOS says *"gh" can't be opened*, open **System Settings →
Privacy & Security**, click **Open Anyway**, and run `gh --version` again.

**4. Sign in to GitHub** (once):
```
gh auth login
```
Answer the questions with the arrow keys and Enter:
1. Where do you use GitHub? **GitHub.com**
2. Preferred protocol for Git operations? **HTTPS**
3. Authenticate Git with your GitHub credentials? **Yes**
4. How would you like to authenticate? **Login with a web browser**
5. Copy the code it shows, then press **Enter**. Your browser opens.
6. Paste the code, click **Continue**, then **Authorize github**.
7. If your company uses single sign-on, sign in when asked, and click **Authorize** next to the company's
   organization.

Check it worked:
```
gh auth status
```
It says *Logged in to github.com*.

**5. Get the app:**
```
cd ~/Documents
gh repo clone <org>/<repo-name>
```
Use the org and repo name from the repo's page on GitHub. The app is now in
`Documents/<repo-name>`.

### Start the app
1. Open the folder it cloned into.
2. Double-click **Launch API Client.bat** (Windows) or **Launch API Client.command** (Mac).
   The first start takes a minute or two. The app opens in your web browser.
4. Optional: double-click **Create Desktop Shortcut** to get an icon for next time.

**Mac, first time only:** if macOS says *"Apple could not verify…"*:
1. Click **Done**.
2. Open **System Settings → Privacy & Security**.
3. Scroll down to *"Launch API Client.command was blocked"* and click **Open Anyway**.
4. Enter your Mac password, then click **Open Anyway** again.

You need **Python 3.10 or newer**. If the launcher says it can't find it, install Python from your company's
software portal or python.org. On Windows, tick **"Add python.exe to PATH"** during install.

---

## 2. The screen

| Where | What it is |
| --- | --- |
| Top left | App name, version (e.g. **v1.2.0**) and when your copy last got new code |
| Top right | **Case** button, **Environment** picker, **Tools** menu, Settings (⚙), Guide (?), Stop (⏻) |
| Left side | Your collections and requests, like Postman |
| Main tabs | **Request**, **Bulk Runner**, **Environments** |
| Tools menu | **AI Assistant**, **Collection Tester**, **Collection Cleaner**, **Database**, **AI setup & Help** |

**Stuck? Click ? (top right).** The **Guide** opens inside the app: what each part is for, the steps for
each job, and what the common errors mean. Type a word in its search box to find a topic. Click **Show me
where** and the app opens the right tab and puts a red box around the button. Each area also has its own
small **?** that opens the Guide at that topic. Its text is in [APP_GUIDE.md](APP_GUIDE.md).

---

## 3. Start a case

When the app opens it asks **Which case are you working on?**

1. Type the **Case #**.
2. Pick the **District · connection**, e.g. *Springfield USD · OneRoster* or *Springfield USD · eSchoolPLUS
   API*.
3. Click **Start case**.

**A district connection** is one district plus one collection (system), like picking the collection and the
environment in Postman. It holds that district's values for every `{{variable}}` the collection's requests
use. For example, `{{domain}}/ims/oneroster/rostering/v1p2/terms/{{sourcedId_term}}` gets `domain` and
`sourcedId_term` from it, so the request is ready to send.

**Not in the list yet?** Click **Add a district connection**:
1. Type the district name, e.g. *Springfield USD*.
2. Pick the **Collection**: OneRoster, eSchoolPLUS, PS SIS...
   **How it signs in** is picked for you (OneRoster: OAuth 2.0). Match the SIS connector: a token / auth URL
   means **OAuth 2.0**. You never set sign-in on a request's Auth tab.
3. The form lists every variable that collection uses:
   - **Address and keys** (e.g. `domain`, `client_id`, `client_secret`): this district's own values. Keys (🔒)
     go in your Keychain / Credential Manager.
   - **Other values** (e.g. `sourcedId_term`): fill them now, or leave them blank and add them later.
4. Click **Save**. It's added and picked for you.

Anything left blank shows as an orange **Not set** warning on the request. Click it to fill it in.

The top bar now shows **Case 01234567** and the connection. Everything you do is labelled with the case #:
**Recent** lookups, **Copy for ticket** and Bulk Runner results. Click the case button to switch to the next
case, or to switch to the district's other collection (e.g. from OneRoster to Schoology).

- **Too many in the list?** Pick one and click **Hide this one**. It's only hidden from *your* case list
  (nothing is deleted). Turn on **Show hidden** to see or unhide them. Nothing is hidden unless you hide it.
- **Same district and collection, different keys** (e.g. admin keys): pick it, click **Another set of
  keys**, and fill in the keys. It shows as e.g. *Springfield USD · OneRoster (Admin)*.
- **Just a quick lookup?** Click **Skip: quick request** (top right of the window). No case # needed, and
  nothing gets a case label. The top bar then shows **Quick request**; click it to start a case later.
- Districts and keys are saved **only on your computer**. Teammates don't get them, and they never go to
  GitHub.

### Set up an environment by hand

An environment is one district's connection: the base URL, keys and ids. **New district** above makes one
for you. To make or change one by hand:

1. Click the **Environments** tab.
2. Click **+** (New environment) above the list.
3. Fill in the values, for example `base_url`, `consumer_key`, `consumer_secret`, `school_id`.
4. Click the 🔒 next to anything secret. Secrets are kept in your Mac Keychain or Windows Credential Manager,
   not in a file.
5. Click **Save**.
6. Click **Test connection**. Green means the keys work.

Pick the environment from the picker at the **top right** before sending anything.

**Where do the keys come from?**
- **Schoology:** `https://<district>.schoology.com/api` (consumer key and secret).
- **OneRoster:** the district's SIS connection setup (base URL, token URL, client id and secret).

---

## 4. Send a request

1. Start a case (or pick the environment at the top right). With no environment, Send refuses a request
   that uses `{{variables}}`.
2. Click a request on the left.
3. Fill in any `{{variables}}`. An orange warning lists the ones still missing.
4. Click **Send**, or press **Ctrl+Enter** (Mac: **⌘Enter**).

Useful buttons:

| Button | What it does |
| --- | --- |
| **All pages** | Gets every page of a OneRoster list |
| **⋮ → Preview** | Shows exactly what will be sent, before sending |
| **⋮ → Copy as cURL** | Copies the request as a cURL command, with the keys hidden |
| **Copy for ticket** | Copies the request, status and key fields for a ticket, with the keys hidden |
| **Recent** | Your last 10 lookups. Click one to run it again |
| 💡 line under the response | Says what an error code means and what to try |

**Ctrl+S** (Mac: **⌘S**) saves the request. You don't need to save to send: **Send** uses what's on the
screen.

**A red line under the URL** means a key, token or password is typed into the request. Send still works, but
Save won't. Click **Move to my environment** on that line: the key goes into your environment (locked) and the
request gets a `{{variable}}` instead.

---

## 5. Bulk Runner (one request for every row of a CSV)

1. Click the **Bulk Runner** tab.
2. Pick the request (or several, to run them in order for each row).
3. Drop in a CSV. The column names must match the variables, e.g. a `user_id` column fills `{{user_id}}`.
4. Optional: set **Expected status** (e.g. `200`) so each row shows pass or fail, and **Delay between calls**
   to go slower.
5. Click **Preview first row** to check it.
6. Click **Run**.

Results are saved automatically. Click a row to see its full response. **Saved runs** lists past runs and
downloads them as a CSV for Excel.

**Requests that change data** (POST, PUT, DELETE) ask you to confirm first. Try 1 or 2 rows before running
the whole file.

---

## 6. Tools menu

### Collection Tester: do the requests still work?
1. Pick the environment at the top right.
2. **Tools → Collection Tester**, then pick the collection (and a folder, if you like).
3. Click **Check files**. This sends nothing. It finds broken files, keys saved in files, empty URLs and ids
   typed into URLs.
4. Click **Run test**. It sends each GET request with that environment.

| Result | Meaning |
| --- | --- |
| **Works** | It answered OK |
| **Check** | It answered, but look at it, e.g. 404: that id may not exist in this district |
| **Broken** | It failed, e.g. 401: the keys were refused |
| **Not sent** | It could change data, or the environment is missing a value. It says which |

- It never sends requests that change data.
- If sign-in is refused 3 times in a row, it stops, so the account isn't locked out.
- Click a row to open that request.

### Collection Cleaner: swap typed-in ids for variables
Turns `building/12345678` into `building/{{school_id}}`, so the request works for any district.

1. Pick the environment at the top right.
2. **Tools → Collection Cleaner**, pick the collection, then click **Scan**.
3. Untick anything you want to leave alone. Change a variable name if you like.
4. Click **Apply**. Leave **"Also put the old values into the environment"** on so the requests keep working.
5. Share the changed files (see section 7).

### AI Assistant (optional, runs on your computer)
Ask questions in plain English, e.g. *"Look up Schoology user 12345 and list their sections."*

1. First time: double-click **Install Local AI (optional)** in the app folder. It downloads 2 to 5 GB.
2. **Tools → AI Assistant**, type your question and press Enter.
3. To ask about a CSV (e.g. a database export), click 📎 next to the chat box and pick the file.

Nothing leaves your computer. It can only read data unless you turn on "Allow AI to change data".

### Database (optional)
One-click sign-in and a list of your database connection files.
1. **Tools → Database → Setup**: type the sign-in commands you normally run in Terminal (one per line) and the
   folders they use.
2. Click **Sign in**, then click a database to open it in your database app.

### AI setup & Help
Ready-to-copy setup for using the app's requests from GitHub Copilot and other AI tools.

---

## 7. Sharing requests with the team

Requests are shared through GitHub. Each request is its own small file in the `collections` folder.

**Share your changes**
1. Edit or add requests in the app and click **Save**.
2. Open GitHub Desktop. Your changed files are listed under **Changes**.
3. Type a short summary, e.g. `Add Get section enrollments request`.
4. Click **Commit to main**, then **Push origin**.

**Get teammates' changes**
1. In GitHub Desktop, click **Fetch origin**, then **Pull origin**.
2. In the app, click ↻ (**Reload from disk**) next to *Collections*, top of the left side.

**Using Terminal instead of GitHub Desktop** (run in the app folder, one at a time):
```
cd ~/Documents/<repo-name>
git pull origin main
git add collections
git commit -m "Add Get section enrollments request"
git push origin main
```
To only get teammates' changes, run just the first two lines.

### Create a request in the app (no Postman needed)
**New request**
1. On the left, click **⋯** next to the collection (or next to a folder) and pick **Add request**.
2. Pick the method (GET, POST…) and type the URL with variables, e.g. `{{base_url}}/users/{{user_id}}`.
3. Add params, headers or a body if needed. Sign-in comes from the collection, so you don't set it again.
4. Pick an environment, click **Send** to try it, then press **Ctrl+S** (Mac: **⌘S**) to save.

**Copy a request:** right-click a request and pick **Duplicate**. Change the copy and save it. This is the
fastest way to make one that's almost the same.

**New folder:** **⋯** next to the collection, then **Add folder**.

**New collection:** click the **New collection** icon next to *Collections* (top of the left side). Then
**⋯ → Variables, auth & description** sets how it signs in, e.g. OAuth 1.0 with `{{consumer_key}}` and
`{{consumer_secret}}`.

Use `{{variables}}` for ids and keys, never real values. Then share it the usual way (above).

### Add a collection from Postman
1. In Postman, click **…** next to the collection, then **Export → Collection v2.1 → Export**.
2. In the app, click the **Import** icon (next to *Collections*, top of the left side) and pick the file.
   It's saved into `collections/`.
   Any keys in the file are swapped for `{{variables}}` on import, so they never reach GitHub.
3. Run **Tools → Collection Cleaner** on it, then click **Apply**.
4. **Bearer token from a "get token" request?** If Postman used a script to save the token, the import sets it
   up for you. If not: collection **⋯ → Variables, auth & description → Auth → Get the token from**, pick
   the request that gets the token, then **Save**. The app sends it first and uses its token.
5. Run **Tools → Collection Tester**: click **Check files**, then **Run test**.
6. Share it with GitHub Desktop (above).

GitHub runs automatic checks on every push. A collection with a real key or a broken file fails the check.

---

## 8. Updates

When there's new app code, a green **Update available** button appears at the top.
1. Click **Update available**, then **Update now**.
2. Click **Restart now**.

The version at the top left changes, along with the time of the update.

You can also check under **Settings (⚙) → Check for updates**.

---

## 9. Keeping data safe

| What | Where it's kept | Goes to GitHub? |
| --- | --- | --- |
| Requests | `collections/` in the repo | Yes, shared with the team |
| Environments | Your app folder, encrypted | No |
| Keys and secrets | Keychain / Credential Manager | No |
| Bulk Runner results, recent lookups | Your app folder, encrypted | No |

- Put real keys only in environments. Requests use `{{variables}}`.
- **Save is blocked** when a key, token or password is typed into a request or collection. Click **Move to my
  environment** and the app puts the key in your environment (with the lock on) and the `{{variable}}` in the
  request. Or click **Go back** and fix it yourself.
- **Keys can't stay in request files.** If one gets into a file anyway (typed by hand, or from an older
  version), the app swaps it for a `{{variable}}` by itself: when it opens, when you click ↻, on import and
  when you commit (GitHub Desktop or Terminal). It tells you which ones. Put your own values in your district
  connection. Only a key typed inside a request's body text is left for you: the commit stops and names it.
- Keep district names, student ids and notes about real people out of request names and descriptions.
- Keys are hidden in anything copied, saved, logged or sent to the AI.
- **Personal data** (names, emails, birth dates) shows in responses for internal tickets. A red line says when
  it's showing. To hide it by default: **Settings (⚙) → Personal data**.
- To delete personal data kept on your computer: **Settings (⚙) → See and delete personal data on this
  computer**.

Your app folder is `C:\Users\<you>\SchoologyAPIClient` (Windows) or `/Users/<you>/SchoologyAPIClient` (Mac).

---

## 10. Common problems

**Need help with a failed request?** Click the bug icon on the response (**Copy troubleshooting log**) and paste it to whoever is helping. It shows what was sent and what came back, with server names, keys, ids and personal data removed.

| Problem | Fix |
| --- | --- |
| The app won't open, or opens an old version | Click ⏻ (top right) to stop it, then start it again |
| Orange warning about variables | Add the missing values to your environment, or type them in |
| "Bearer: the token is empty" | Collection **⋯ → Variables, auth & description → Auth → Get the token from**: pick the request that gets the token |
| 401 Unauthorized | The keys are wrong or expired. Check them on the Environments tab and click **Test connection** |
| 403 Forbidden | The keys work but don't have permission for that call |
| 404 Not Found | On a OneRoster request the app checks why and the 💡 line says which it is: the connection's address is wrong (click **Use this address** to fix it), the id isn't in this district (it names the id), or the SIS doesn't have that list. A 404 is never the sign-in: a wrong key gives 401. |
| 429 Too Many Requests | Slow down. In the Bulk Runner, raise **Delay between calls** |
| Push says "Invalid username or token" | Sign in again in GitHub Desktop (**Settings → Accounts**) |
| Push says 403 or permission denied | Ask the repo owner for Write access |
| Error mentions SAML or SSO | On github.com: profile → **Settings → Applications**, then **Grant** next to the org |
| A request file won't load | The app names the file. Fix it, or discard the change in GitHub Desktop |
| GitHub's check fails: "Real keys or passwords in request files" | Open the app: it swaps every key in the shared request files for a `{{variable}}` and tells you which. Commit and push the changed files in GitHub Desktop, then ask the district for new keys: the old ones were on GitHub. Without opening the app: `.venv/bin/python -m restclient.key_guard --clean` (Windows: `.venv\Scripts\python -m restclient.key_guard --clean`) |
| Where are my CSV results? | **Bulk Runner → Saved runs** |
| I deleted something by mistake | Not pushed yet: discard the change in GitHub Desktop. Otherwise, check `SchoologyAPIClient/trash` |
| How do I stop the app? | Click ⏻ (top right) |
