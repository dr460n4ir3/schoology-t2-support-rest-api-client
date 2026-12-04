# Postman vs Schoology REST API Client

A side-by-side look at Postman and this app for Schoology T2 support work.

Postman is a general-purpose tool for building and testing any API. This app does one job: Schoology and
OneRoster support. It does that job with fewer steps and more safety built in. Postman's features and plans
change often, so check postman.com for the latest.

See also: [User Guide](USER_GUIDE.md) · [FAQ](FAQ.md) · [How It Was Built](HOW_IT_WAS_BUILT.md)

---

## At a glance

| | Postman | Schoology REST API Client |
| --- | --- | --- |
| **Made for** | Any API, any team | Schoology T2 support: Schoology API and OneRoster 1.1 / 1.2 |
| **Runs** | Desktop app or web, with a Postman account | On your own computer, in your browser; no account |
| **Where your work is kept** | Postman's cloud, by default | Requests in the team's GitHub repo; everything else on your computer |
| **Cost** | Free plan, plus paid plans for larger teams and more features | Free; no licenses or seats |
| **Learning curve** | Many features, built for developers | Built for support staff; plain-English tips |
| **Comes with** | An empty workspace | Ready-made Schoology and OneRoster requests |

---

## Feature by feature

### Sending requests

| Feature | Postman | Schoology REST API Client |
| --- | --- | --- |
| Collections, folders, requests | Yes | Yes |
| Environments and `{{variables}}` | Yes (global, collection, environment, data, local) | Yes (collection, environment, CSV / run-time) |
| Warns about variables with no value | Highlights them | Orange warning listing each one, before sending |
| OAuth 1.0 (Schoology) | Yes | Yes (HMAC-SHA1, HMAC-SHA256, PLAINTEXT) |
| OAuth 2.0 client credentials (OneRoster) | Yes, with a token helper | Yes; tokens are fetched, cached and renewed on their own |
| One collection, different sign-in per SIS | Per-environment setup by hand | Built in: an environment can override the collection's sign-in |
| Schoology 303 redirects (e.g. `/users/me`) | Follows them; signing may need care | Re-signs each redirect on its own |
| Get every page of a OneRoster list | Needs a script or a loop | One **All pages** switch |
| Copy as cURL | Yes | Yes, with keys hidden |
| Pre-request and test scripts (JavaScript) | Yes | No; common needs are built in instead |
| SOAP / XML APIs | Yes, and can import WSDL files | Yes, by hand: a **Text / XML** body plus headers; no WSDL import |
| GraphQL | Yes, with a query editor and schema help | Basic: send the query as a JSON body; no editor or schema help |
| WebSocket, Socket.IO, gRPC, MQTT | Yes | No |
| File uploads and binary bodies | Yes | No: forms send text fields only |

### Support work

| Feature | Postman | Schoology REST API Client |
| --- | --- | --- |
| Plain-English meaning of errors | No | 💡 line under each error, with what to try |
| Copy for ticket | No | One click: request, status, meaning and key fields, keys hidden |
| Recent lookups | History, kept in Postman | Last 10 lookups with their ids, kept only on your computer |
| Test an environment's keys | Send a request by hand | **Test connection**, or test every environment at once |
| Check which requests in a collection work | Collection Runner plus test scripts | **Collection Tester**: Works / Check / Broken / Not sent, no scripts |
| Clean hard-coded ids out of URLs | By hand | **Collection Cleaner**: finds them and suggests `{{variables}}` |

### Bulk runs from a CSV

| Feature | Postman | Schoology REST API Client |
| --- | --- | --- |
| One request per CSV row | Collection Runner with a data file | **Bulk Runner** |
| Several requests in order per row | Yes | Yes |
| Pass a value from one response to the next | Test scripts | Built in, e.g. `id=data.id`, no scripts |
| Expected status check | Test scripts | One box, e.g. `200` or `2xx` |
| Retry when rate-limited (429) | Script or by hand | One switch, on by default |
| Confirm before changing data | No | Asks first for POST, PUT and DELETE runs |
| Results | In Postman; export as JSON | Saved on your computer; download as an Excel-ready CSV |

### Safety and privacy

| Feature | Postman | Schoology REST API Client |
| --- | --- | --- |
| Where keys are kept | Secret variables, or Postman Vault | Mac Keychain / Windows Credential Manager |
| Keys hidden on screen | Secret variables are masked | Masked, and blanked out of every copy, download, log and AI message |
| Stops keys reaching shared requests | Up to you | Blocks sharing a request with a real key; GitHub's check fails too |
| Student data in responses | Request history syncs to Postman's cloud when signed in | Stays on your computer; local files are encrypted |
| Hide personal data | No | Setting to hide names, emails and birth dates, with a red warning when showing |
| Delete personal data from your computer | No | One button in Settings |

### Working as a team

| Feature | Postman | Schoology REST API Client |
| --- | --- | --- |
| Share requests | Team workspaces in Postman's cloud | The team's GitHub repo, one small file per request |
| See who changed what | Activity feed (depends on plan) | Full git history: every change, who made it and when |
| Review changes before they go in | Forks and pull requests (depends on plan) | GitHub pull requests, if you want them |
| Seats and plan limits | Depend on the plan | None |
| Each person's keys stay private | Yes, with current values | Yes, keys never leave each computer |

### AI help

| Feature | Postman | Schoology REST API Client |
| --- | --- | --- |
| Built-in AI | Postbot, which runs in Postman's cloud | Optional local AI (Ollama) that runs on your computer |
| AI looks up data for you | Limited | Yes, using your saved requests, read-only by default |
| Ask about your own documents | No | Yes: add PDFs, Word and text files to a local knowledge base |
| Connect Copilot and other AI tools | Through Postman's own tools | Built-in MCP server, read-only by default |

### Other

| Feature | Postman | Schoology REST API Client |
| --- | --- | --- |
| Import and export Postman collections | Yes | Yes (Postman v2.1), and environments |
| Command line | Newman / Postman CLI | `restclient.cli`: `list`, `check`, `send`, `run` |
| Mock servers, monitors, API docs publishing | Yes | No |
| Updates | Automatic | **Update available** button pulls the team's latest version |
| Works offline (except the API itself) | Limited without an account | Yes |

---

## Where Postman is better

- **Any API, any protocol:** WebSocket, Socket.IO, gRPC and MQTT, plus GraphQL and SOAP tools.
- **Scripting:** JavaScript before and after each request, for anything unusual.
- **Developer extras:** mock servers, scheduled monitors and published API docs.
- **No setup:** install it and sign in. No Python or git needed.

## What this app doesn't have

None of these are needed for everyday Schoology and OneRoster work. They're listed so nobody is surprised.

**Kinds of API**
- WebSocket, Socket.IO, gRPC and MQTT (live connections, not one request and one answer).
- A GraphQL editor with schema help (plain GraphQL queries still work as a JSON body).
- WSDL import for SOAP (SOAP requests still work by hand as an XML body).

**Sending requests**
- File uploads and binary bodies.
- Sign-in types: Digest, NTLM, AWS Signature, Hawk and Akamai EdgeGrid.
- OAuth 2.0 types other than client credentials, such as authorization code (a browser sign-in) and password.
- Client certificates.
- Proxy settings inside the app.
- A cookie manager.
- Pre-request and test scripts.
- Most of Postman's random-value variables. It has `{{$guid}}`, `{{$timestamp}}`, `{{$isoTimestamp}}` and
  `{{$randomInt}}`.
- Code snippets in other languages. It has cURL only.

**Importing**
- cURL commands, OpenAPI / Swagger files and WSDL files. It imports Postman collections and environments.

**Responses and testing**
- A full history of every request. It keeps the last 10 lookups.
- Saved example responses, and the visualizer (charts and tables from a response).
- Checks beyond the status code, load testing and scheduled monitors.

**Platform**
- Mock servers, published API docs, API design (specs), Flows, and workspaces with comments.

## Where this app is better for T2 support

- **Ready on day one:** Schoology and OneRoster requests and sign-in already set up.
- **Fewer steps:** paging, token renewal, redirects, retries and checks are switches, not scripts.
- **Safer by default:** keys in the keychain, encrypted local files, nothing in a third-party cloud, and a
  confirmation before changing data.
- **Ticket-ready:** error tips and Copy for ticket, with keys hidden.
- **Tools for the team's collections:** the Tester and Cleaner keep shared requests working and clean.
- **Free, with no seat limits:** the whole team shares through GitHub.

## When to use which

| Task | Use |
| --- | --- |
| Look up a Schoology or OneRoster user, section or enrollment | This app |
| Bulk update or check records from a CSV | This app |
| Check a district's keys work | This app |
| Write up an API problem for a ticket | This app |
| WebSocket or gRPC, file uploads, or custom scripts | Postman |
| Mock servers or scheduled monitors | Postman |
