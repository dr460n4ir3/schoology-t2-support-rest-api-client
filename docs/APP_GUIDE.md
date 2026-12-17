# App Guide

This is the text of the **Guide** inside the app (the **?** button, top right, and the small **?** beside each area). Edit it here and the app shows the change after a restart.

Each `##` section is one topic. The hidden line under each heading tells the app the topic's id, icon, which tab **Show me where** opens, which control it boxes in red (a `g-...` class in `ui.py`) and the related topics. Keep the parts in this order: **What it's for**, **Where**, numbered steps, a table, **Good to know**. `tests/test_guide.py` checks every tab and control named here exists.

---

## Start here
<!-- id: start | icon: flag | tab: Request | spot: g-case | see: connection, request, errors -->

**What it's for:** The whole job in five steps: case, district, request, send, copy to the ticket.

**Where:** The case window opens when the app starts. Later: the Case button, top right.

1. Type the **Case #**.
2. Pick the **District · connection**. Not in the list? Click **Add a district connection**.
3. Click **Start case**.
4. Click a request on the left, then click **Send**.
5. Click **Copy for ticket** and paste it into the case.

**Good to know**

- Just a quick lookup? Click **Skip: quick request**. No case # is needed.
- Every part of the screen has a small **?**. Click it for help on that part.
- You never paste a token or set sign-in on a request. The district connection does it.

---

## Cases
<!-- id: case | icon: work | tab: Request | spot: g-case | see: connection -->

**What it's for:** A case labels what you do with the case #: recent lookups, Copy for ticket and Bulk Runner results.

**Where:** Top right: the Case button. It shows the case # you are on.

1. Click the **Case** button (top right).
2. Type the **Case #** and pick the **District · connection**.
3. Click **Start case**.

**Good to know**

- Next case, or the same district's other system (e.g. OneRoster to Schoology): click the Case button again.
- Too many in the list? Pick one and click **Hide this one**. It is hidden only for you. Nothing is deleted.
- Same district, different keys (e.g. admin keys): pick it and click **Another set of keys**.
- Cases and districts are saved only on your computer.

---

## District connections
<!-- id: connection | icon: hub | tab: Request | spot: g-case | see: signin, environments -->

**What it's for:** One district plus one collection (system). It holds that district's address, keys and ids, so every request is ready to send.

**Where:** Case window: Add a district connection. Change one later on the Environments tab.

1. In the case window, click **Add a district connection**.
2. Type the district name and pick the **Collection** (OneRoster, Schoology API...).
3. Check **How it signs in**. It is picked for you. In the district's SIS connector, a token / auth URL means **OAuth 2.0**. No token URL means **OAuth 1.0**.
4. Paste the address and keys. OneRoster: from the district's SIS connector in Schoology. Schoology: from `https://<district>.schoology.com/api`.
5. Click **Save**. It is added and picked for you.

**Good to know**

- Values with a lock go to your Keychain / Credential Manager. They never go to GitHub.
- Anything left blank shows later as an orange **Not set** warning. Click it to fill it in.
- For OneRoster, the form warns you when the address is missing its `/ims/oneroster/...` path.
- A district connection and an environment are the same thing.

---

## How sign-in works
<!-- id: signin | icon: key | tab: Environments | spot: g-envs | see: connection, errors -->

**What it's for:** You never paste a token. The app signs in with the connection's keys each time you click Send.

**Where:** Set once per district: How it signs in, on the district connection.

1. **OAuth 2.0 (OneRoster):** the app sends the key and secret to the **token URL**, gets a token, and adds it to your request as `Authorization: Bearer`.
2. The token is reused until just before it expires. Then the app gets a new one by itself.
3. If the token server wants a **scope**, the app finds the standard OneRoster one.
4. If the district answers **401**, the app gets a fresh token once and tries again.
5. **OAuth 1.0 (Schoology):** there is no token. Each request is signed with the consumer key and secret.

**Good to know**

- The connection's **How it signs in** wins over OAuth settings a Postman import copied onto the requests.
- A request's **Auth** tab shows an orange note when it is not being used.
- To see what was sent, open **Request sent** under the response. Keys and tokens show as [hidden].
- Old way: set **How it signs in** to **Same as the collection**. Then each request's Auth tab is used.

---

## Send a request
<!-- id: request | icon: send | tab: Request | spot: g-send | see: response, errors, collections -->

**What it's for:** Pick a saved request, fill in what it needs, and send it to the district.

**Where:** Request tab. Requests are listed on the left.

1. Start a case, or pick the connection in **Environment** (top right).
2. Click a request on the left.
3. Fill in any `{{variables}}`. An orange line lists the ones still missing. Click one to fill it in.
4. Click **Send**, or press **Ctrl+Enter** (Mac: **⌘Enter**).

| On the screen | What it does |
| --- | --- |
| `{{name}}` in the URL | A variable. Its value comes from the district connection. Click it to see or change the value. |
| **All pages** | Gets every page of a OneRoster list, not only the first. |
| **⋮ → Preview** | Shows exactly what will be sent, before sending. |
| **⋮ → Copy as cURL** | Copies the request as a cURL command, with the keys hidden. |
| **Recent** | Your last lookups. Click one to run it again. |
| A red line under the URL | A key or token is typed into the request. Click **Move to my environment**. |

**Good to know**

- You don't need to save to send. **Ctrl+S** (Mac: **⌘S**) saves the request for the team.

---

## Read the response
<!-- id: response | icon: receipt_long | tab: Request | spot: g-response | see: errors -->

**What it's for:** The district's answer: the status, the data, and exactly what was sent.

**Where:** Request tab, under the request.

| On the screen | What it is |
| --- | --- |
| The coloured status | **200** worked. **401** sign-in was refused. **404** not found. The 💡 line under it says what the code means and what to try. |
| **Body** | The data that came back. |
| **Headers** | The response headers. |
| **Request sent** | The exact address and headers that were sent. Keys and tokens show as [hidden]. |
| **Copy for ticket** | Copies the request, status, meaning and key fields for the case, with keys hidden. |
| **Show personal data** | Shows or hides names, emails, birth dates, phones and addresses. |

---

## When it fails
<!-- id: errors | icon: report_problem | tab: Request | spot: g-response | see: signin, connection -->

**What it's for:** What the common errors mean and what to try first.

**Where:** The 💡 line and the red line under the response say what went wrong.

| You see | What to do |
| --- | --- |
| **401 Unauthorized** | The keys are wrong or expired, or the sign-in type is wrong. Environments tab: check **How it signs in** matches the SIS connector, then click **Test connection**. |
| **Getting a token failed** | The red line shows what the token server said. HTTP 404: the token URL is wrong. invalid_client: the key or secret is wrong. 403: the API app is off in the SIS. |
| **404 Not Found** | On a OneRoster request the app checks why and the 💡 line says which it is: the connection's address is wrong (click **Use this address** to fix it), the id isn't in this district (it names the id), or the SIS doesn't have that list. A 404 is never the sign-in: a wrong key gives 401. |
| **403 Forbidden** | The keys work but aren't allowed to make that call. |
| **429 Too Many Requests** | Slow down. In the Bulk Runner, raise **Delay between calls**. |
| Orange **Not set** | A `{{variable}}` has no value. Click it and fill it in. |
| **Unknown variable(s)** | No district connection is picked. Start a case. |
| Red line under the URL | A key is typed into the request. Click **Move to my environment**. |
| **SSL certificate problem** | Settings (⚙): turn on **Use system certificates**. |

---

## Collections and requests
<!-- id: collections | icon: inventory_2 | tab: Request | spot: g-tree | see: share, safe -->

**What it's for:** The team's saved requests, grouped by system. Everyone gets the same ones through GitHub.

**Where:** Left side.

1. New request: click **⋯** next to a collection or folder, then **Add request**.
2. Pick the method and type the address with variables, e.g. `{{base_url}}/users/{{user_id}}`.
3. Click **Send** to try it.
4. Press **Ctrl+S** (Mac: **⌘S**) to save it.

**Good to know**

- Fastest way to make one that is almost the same: right-click a request and pick **Duplicate**.
- From Postman: export the collection (v2.1), then click the **Import** icon above the list.
- Use `{{variables}}` for ids and keys, never real values. Save refuses a request with a key in it.
- After pulling teammates' changes, click **↻** above the list.

---

## Environments tab
<!-- id: environments | icon: tune | tab: Environments | spot: g-envs | see: connection, signin -->

**What it's for:** Where a district connection's values live. Change its keys, ids and how it signs in here.

**Where:** Environments tab.

1. Click the **Environments** tab.
2. Click a connection in the list.
3. Change **How it signs in** or any value. Click the lock next to anything secret.
4. Click **Save**.
5. Click **Test connection**. Green means the keys work.

**Good to know**

- Use any value in a request as `{{name}}`.
- **+** makes a connection by hand. The case window's **Add a district connection** is easier.
- Everything here is saved only on your computer.

---

## Bulk Runner
<!-- id: bulk | icon: playlist_play | tab: Bulk Runner | spot:  | see: request -->

**What it's for:** Runs a request once for every row of a CSV file, e.g. look up 200 users.

**Where:** Bulk Runner tab.

1. Click the **Bulk Runner** tab.
2. Pick the request (or several, to run in order for each row).
3. Drop in a CSV. Column names must match the variables: a `user_id` column fills `{{user_id}}`.
4. Click **Preview first row** to check it.
5. Click **Run**.

**Good to know**

- Requests that change data (POST, PUT, DELETE) ask you to confirm. Try 1 or 2 rows first.
- Set **Expected status** (e.g. 200) so each row shows pass or fail.
- Results are saved. **Saved runs** lists them and downloads a CSV for Excel.

---

## Tools menu
<!-- id: tools | icon: handyman | tab: Request | spot: g-tools | see:  -->

**What it's for:** Extra helpers. Each one opens as its own tab.

**Where:** Top right: Tools.

| Tool | What it does |
| --- | --- |
| **Collection Tester** | Checks a collection's files and sends its GET requests to see if they still work. It never sends a request that changes data. |
| **Collection Cleaner** | Swaps ids typed into addresses for `{{variables}}`, so a request works for any district. Run it after a Postman import. |
| **AI Assistant** | Ask in plain English. Optional, and it runs on your computer. |
| **Database** | One-click sign-in and a list of your database connection files. Optional. |
| **AI setup & Help** | Setup for using the app's requests from GitHub Copilot and other AI tools. |

---

## Keeping keys and data safe
<!-- id: safe | icon: shield | tab: Request | spot: g-settings | see: collections -->

**What it's for:** Requests are shared with the team. Keys and district data stay on your computer.

**Where:** Settings (⚙), top right, has the personal data switches.

| What | Where it is kept |
| --- | --- |
| Requests | In the `collections` folder. Shared with the team through GitHub. |
| District connections | In your app folder, encrypted. Never go to GitHub. |
| Keys and secrets | In your Keychain / Credential Manager. Never go to GitHub. |
| Results and recent lookups | In your app folder, encrypted. Never go to GitHub. |

**Good to know**

- Put real keys only in a district connection. Requests use `{{variables}}`.
- Save refuses a request with a key, token or password typed into it.
- Keys are hidden in anything copied, saved, logged or sent to the AI.
- Keep district names and student ids out of request names and notes.
- A key can't stay in a request file. The app swaps it for a `{{variable}}` by itself: on import, when the app opens, and when you commit. It tells you which ones, so you can put your own in your district connection.
- GitHub's check says "Real keys or passwords in request files"? Open the app (it takes them out), commit and push the changed files, then ask the district for new keys.

---

## Sharing and updates
<!-- id: share | icon: groups | tab: Request | spot: g-tree | see: collections -->

**What it's for:** Requests are shared through GitHub. The app tells you when there is a newer version.

**Where:** GitHub Desktop for requests. The green Update available button for the app.

1. Share: save your request in the app, open GitHub Desktop, type a short summary, click **Commit to main**, then **Push origin**.
2. Get teammates' requests: in GitHub Desktop click **Fetch origin**, then **Pull origin**. In the app, click **↻** above the list on the left.
3. Update the app: click the green **Update available** button (top), then **Update now**, then **Restart now**.

**Good to know**

- The version and the date of your copy are at the top left.
