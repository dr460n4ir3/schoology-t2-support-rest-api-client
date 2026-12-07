"""The in-app guide: what each part of the app is for, and how to do the common jobs.

Reading the code to learn what the app does? Start here. Each Topic below describes one part of the app in
the words a support agent sees, names the tab it lives on, and points at the control that starts it.

One list, three uses:
  - the Guide window (the ? button, top right)
  - the small ? buttons beside each area, which open the Guide at that topic
  - "Show me where", which opens the tab and puts a red box around the control (Topic.spot)

To change what the app tells people, edit the text here. Nothing else needs to change. The text is Markdown.
tests/test_guide.py checks that every tab and spot named here exists in the app.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Topic:
    id: str
    title: str
    icon: str
    summary: str  # one line: what it is for
    where: str = ""  # where it is on the screen, in words
    steps: list[str] = field(default_factory=list)  # numbered steps
    table: list[tuple[str, str]] = field(default_factory=list)  # (thing, what it means / what to do)
    table_head: tuple[str, str] = ("What", "What it means")
    tips: list[str] = field(default_factory=list)  # good to know
    tab: str = ""  # the tab "Show me where" opens (a name from ui.py: Request, Bulk Runner, Environments, a tool)
    spot: str = ""  # css class of the control "Show me where" boxes in red (set in ui.py with .classes("g-..."))
    see: list[str] = field(default_factory=list)  # ids of related topics

    def text(self) -> str:
        """Everything in the topic as one string (for search)."""
        rows = [f"{a} {b}" for a, b in self.table]
        return " ".join([self.title, self.summary, self.where, *self.steps, *rows, *self.tips]).lower()


TOPICS: list[Topic] = [
    Topic(
        id="start", title="Start here", icon="flag",
        summary="The whole job in five steps: case, district, request, send, copy to the ticket.",
        where="The case window opens when the app starts. Later: the Case button, top right.",
        steps=[
            "Type the **Case #**.",
            "Pick the **District · connection**. Not in the list? Click **Add a district connection**.",
            "Click **Start case**.",
            "Click a request on the left, then click **Send**.",
            "Click **Copy for ticket** and paste it into the case.",
        ],
        tips=[
            "Just a quick lookup? Click **Skip: quick request**. No case # is needed.",
            "Every part of the screen has a small **?**. Click it for help on that part.",
            "You never paste a token or set sign-in on a request. The district connection does it.",
        ],
        tab="Request", spot="g-case", see=["connection", "request", "errors"],
    ),
    Topic(
        id="case", title="Cases", icon="work",
        summary="A case labels what you do with the case #: recent lookups, Copy for ticket and Bulk Runner "
                "results.",
        where="Top right: the Case button. It shows the case # you are on.",
        steps=[
            "Click the **Case** button (top right).",
            "Type the **Case #** and pick the **District · connection**.",
            "Click **Start case**.",
        ],
        tips=[
            "Next case, or the same district's other system (e.g. OneRoster to Schoology): click the Case "
            "button again.",
            "Too many in the list? Pick one and click **Hide this one**. It is hidden only for you. Nothing is "
            "deleted.",
            "Same district, different keys (e.g. admin keys): pick it and click **Another set of keys**.",
            "Cases and districts are saved only on your computer.",
        ],
        tab="Request", spot="g-case", see=["connection"],
    ),
    Topic(
        id="connection", title="District connections", icon="hub",
        summary="One district plus one collection (system). It holds that district's address, keys and ids, so "
                "every request is ready to send.",
        where="Case window: Add a district connection. Change one later on the Environments tab.",
        steps=[
            "In the case window, click **Add a district connection**.",
            "Type the district name and pick the **Collection** (OneRoster, Schoology API...).",
            "Check **How it signs in**. It is picked for you. In the district's SIS connector, a token / auth "
            "URL means **OAuth 2.0**. No token URL means **OAuth 1.0**.",
            "Paste the address and keys. OneRoster: from the district's SIS connector in Schoology. Schoology: "
            "from `https://<district>.schoology.com/api`.",
            "Click **Save**. It is added and picked for you.",
        ],
        tips=[
            "Values with a lock go to your Keychain / Credential Manager. They never go to GitHub.",
            "Anything left blank shows later as an orange **Not set** warning. Click it to fill it in.",
            "For OneRoster, the form warns you when the address is missing its `/ims/oneroster/...` path.",
            "A district connection and an environment are the same thing.",
        ],
        tab="Request", spot="g-case", see=["signin", "environments"],
    ),
    Topic(
        id="signin", title="How sign-in works", icon="key",
        summary="You never paste a token. The app signs in with the connection's keys each time you click Send.",
        where="Set once per district: How it signs in, on the district connection.",
        steps=[
            "**OAuth 2.0 (OneRoster):** the app sends the key and secret to the **token URL**, gets a token, "
            "and adds it to your request as `Authorization: Bearer`.",
            "The token is reused until just before it expires. Then the app gets a new one by itself.",
            "If the token server wants a **scope**, the app finds the standard OneRoster one.",
            "If the district answers **401**, the app gets a fresh token once and tries again.",
            "**OAuth 1.0 (Schoology):** there is no token. Each request is signed with the consumer key and "
            "secret.",
        ],
        tips=[
            "The connection's **How it signs in** wins over OAuth settings a Postman import copied onto the "
            "requests.",
            "A request's **Auth** tab shows an orange note when it is not being used.",
            "To see what was sent, open **Request sent** under the response. Keys and tokens show as [hidden].",
            "Old way: set **How it signs in** to **Same as the collection**. Then each request's Auth tab is "
            "used.",
        ],
        tab="Environments", spot="g-envs", see=["connection", "errors"],
    ),
    Topic(
        id="request", title="Send a request", icon="send",
        summary="Pick a saved request, fill in what it needs, and send it to the district.",
        where="Request tab. Requests are listed on the left.",
        steps=[
            "Start a case, or pick the connection in **Environment** (top right).",
            "Click a request on the left.",
            "Fill in any `{{variables}}`. An orange line lists the ones still missing. Click one to fill it in.",
            "Click **Send**, or press **Ctrl+Enter** (Mac: **⌘Enter**).",
        ],
        table=[
            ("`{{name}}` in the URL", "A variable. Its value comes from the district connection. Click it to see "
                                      "or change the value."),
            ("**All pages**", "Gets every page of a OneRoster list, not only the first."),
            ("**⋮ → Preview**", "Shows exactly what will be sent, before sending."),
            ("**⋮ → Copy as cURL**", "Copies the request as a cURL command, with the keys hidden."),
            ("**Recent**", "Your last lookups. Click one to run it again."),
            ("A red line under the URL", "A key or token is typed into the request. Click **Move to my "
                                         "environment**."),
        ],
        table_head=("On the screen", "What it does"),
        tips=["You don't need to save to send. **Ctrl+S** (Mac: **⌘S**) saves the request for the team."],
        tab="Request", spot="g-send", see=["response", "errors", "collections"],
    ),
    Topic(
        id="response", title="Read the response", icon="receipt_long",
        summary="The district's answer: the status, the data, and exactly what was sent.",
        where="Request tab, under the request.",
        table=[
            ("The coloured status", "**200** worked. **401** sign-in was refused. **404** not found. The 💡 line "
                                    "under it says what the code means and what to try."),
            ("**Body**", "The data that came back."),
            ("**Headers**", "The response headers."),
            ("**Request sent**", "The exact address and headers that were sent. Keys and tokens show as "
                                 "[hidden]."),
            ("**Copy for ticket**", "Copies the request, status, meaning and key fields for the case, with keys "
                                    "hidden."),
            ("**Show personal data**", "Shows or hides names, emails, birth dates, phones and addresses."),
        ],
        table_head=("On the screen", "What it is"),
        tab="Request", spot="g-response", see=["errors"],
    ),
    Topic(
        id="errors", title="When it fails", icon="report_problem",
        summary="What the common errors mean and what to try first.",
        where="The 💡 line and the red line under the response say what went wrong.",
        table=[
            ("**401 Unauthorized**", "The keys are wrong or expired, or the sign-in type is wrong. Environments "
                                     "tab: check **How it signs in** matches the SIS connector, then click **Test "
                                     "connection**."),
            ("**Getting a token failed**", "The red line shows what the token server said. HTTP 404: the token "
                                           "URL is wrong. invalid_client: the key or secret is wrong. 403: the "
                                           "API app is off in the SIS."),
            ("**404 Not Found**", "That id doesn't exist in this district, or the address is missing its path. "
                                  "Read the 💡 line."),
            ("**403 Forbidden**", "The keys work but aren't allowed to make that call."),
            ("**429 Too Many Requests**", "Slow down. In the Bulk Runner, raise **Delay between calls**."),
            ("Orange **Not set**", "A `{{variable}}` has no value. Click it and fill it in."),
            ("**Unknown variable(s)**", "No district connection is picked. Start a case."),
            ("Red line under the URL", "A key is typed into the request. Click **Move to my environment**."),
            ("**SSL certificate problem**", "Settings (⚙): turn on **Use system certificates**."),
        ],
        table_head=("You see", "What to do"),
        tab="Request", spot="g-response", see=["signin", "connection"],
    ),
    Topic(
        id="collections", title="Collections and requests", icon="inventory_2",
        summary="The team's saved requests, grouped by system. Everyone gets the same ones through GitHub.",
        where="Left side.",
        steps=[
            "New request: click **⋯** next to a collection or folder, then **Add request**.",
            "Pick the method and type the address with variables, e.g. `{{base_url}}/users/{{user_id}}`.",
            "Click **Send** to try it.",
            "Press **Ctrl+S** (Mac: **⌘S**) to save it.",
        ],
        tips=[
            "Fastest way to make one that is almost the same: right-click a request and pick **Duplicate**.",
            "From Postman: export the collection (v2.1), then click the **Import** icon above the list.",
            "Use `{{variables}}` for ids and keys, never real values. Save refuses a request with a key in it.",
            "After pulling teammates' changes, click **↻** above the list.",
        ],
        tab="Request", spot="g-tree", see=["share", "safe"],
    ),
    Topic(
        id="environments", title="Environments tab", icon="tune",
        summary="Where a district connection's values live. Change its keys, ids and how it signs in here.",
        where="Environments tab.",
        steps=[
            "Click the **Environments** tab.",
            "Click a connection in the list.",
            "Change **How it signs in** or any value. Click the lock next to anything secret.",
            "Click **Save**.",
            "Click **Test connection**. Green means the keys work.",
        ],
        tips=[
            "Use any value in a request as `{{name}}`.",
            "**+** makes a connection by hand. The case window's **Add a district connection** is easier.",
            "Everything here is saved only on your computer.",
        ],
        tab="Environments", spot="g-envs", see=["connection", "signin"],
    ),
    Topic(
        id="bulk", title="Bulk Runner", icon="playlist_play",
        summary="Runs a request once for every row of a CSV file, e.g. look up 200 users.",
        where="Bulk Runner tab.",
        steps=[
            "Click the **Bulk Runner** tab.",
            "Pick the request (or several, to run in order for each row).",
            "Drop in a CSV. Column names must match the variables: a `user_id` column fills `{{user_id}}`.",
            "Click **Preview first row** to check it.",
            "Click **Run**.",
        ],
        tips=[
            "Requests that change data (POST, PUT, DELETE) ask you to confirm. Try 1 or 2 rows first.",
            "Set **Expected status** (e.g. 200) so each row shows pass or fail.",
            "Results are saved. **Saved runs** lists them and downloads a CSV for Excel.",
        ],
        tab="Bulk Runner", see=["request"],
    ),
    Topic(
        id="tools", title="Tools menu", icon="handyman",
        summary="Extra helpers. Each one opens as its own tab.",
        where="Top right: Tools.",
        table=[
            ("**Collection Tester**", "Checks a collection's files and sends its GET requests to see if they "
                                      "still work. It never sends a request that changes data."),
            ("**Collection Cleaner**", "Swaps ids typed into addresses for `{{variables}}`, so a request works "
                                       "for any district. Run it after a Postman import."),
            ("**AI Assistant**", "Ask in plain English. Optional, and it runs on your computer."),
            ("**Database**", "One-click sign-in and a list of your database connection files. Optional."),
            ("**AI setup & Help**", "Setup for using the app's requests from GitHub Copilot and other AI "
                                    "tools."),
        ],
        table_head=("Tool", "What it does"),
        tab="Request", spot="g-tools",
    ),
    Topic(
        id="safe", title="Keeping keys and data safe", icon="shield",
        summary="Requests are shared with the team. Keys and district data stay on your computer.",
        where="Settings (⚙), top right, has the personal data switches.",
        table=[
            ("Requests", "In the `collections` folder. Shared with the team through GitHub."),
            ("District connections", "In your app folder, encrypted. Never go to GitHub."),
            ("Keys and secrets", "In your Keychain / Credential Manager. Never go to GitHub."),
            ("Results and recent lookups", "In your app folder, encrypted. Never go to GitHub."),
        ],
        table_head=("What", "Where it is kept"),
        tips=[
            "Put real keys only in a district connection. Requests use `{{variables}}`.",
            "Save and commit both refuse a request with a key, token or password typed into it.",
            "Keys are hidden in anything copied, saved, logged or sent to the AI.",
            "Keep district names and student ids out of request names and notes.",
        ],
        tab="Request", spot="g-settings", see=["collections"],
    ),
    Topic(
        id="share", title="Sharing and updates", icon="groups",
        summary="Requests are shared through GitHub. The app tells you when there is a newer version.",
        where="GitHub Desktop for requests. The green Update available button for the app.",
        steps=[
            "Share: save your request in the app, open GitHub Desktop, type a short summary, click **Commit to "
            "main**, then **Push origin**.",
            "Get teammates' requests: in GitHub Desktop click **Fetch origin**, then **Pull origin**. In the "
            "app, click **↻** above the list on the left.",
            "Update the app: click the green **Update available** button (top), then **Update now**, then "
            "**Restart now**.",
        ],
        tips=["The version and the date of your copy are at the top left."],
        tab="Request", spot="g-tree", see=["collections"],
    ),
]

_BY_ID = {t.id: t for t in TOPICS}


def topic(topic_id: str) -> Topic:
    return _BY_ID.get(topic_id, TOPICS[0])


def find(words: str) -> list[Topic]:
    """Topics containing every word typed (all of them when nothing is typed)."""
    wanted = (words or "").lower().split()
    return [t for t in TOPICS if all(w in t.text() for w in wanted)]


def markdown(t: Topic) -> str:
    """One topic as Markdown, as the Guide window shows it."""
    out = []
    if t.steps:
        out += [f"{i}. {s}" for i, s in enumerate(t.steps, 1)] + [""]
    if t.table:
        out += [f"| {t.table_head[0]} | {t.table_head[1]} |", "| --- | --- |"]
        out += [f"| {a} | {b} |" for a, b in t.table] + [""]
    if t.tips:
        out += ["**Good to know**", ""] + [f"- {tip}" for tip in t.tips]
    return "\n".join(out)
