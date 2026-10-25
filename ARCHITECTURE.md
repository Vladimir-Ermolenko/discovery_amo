# Discovery AMO: Architecture

This document is meant to be pasted into an AI assistant (e.g. Claude) as context so it can understand this project and help build new features. It describes what the system does, how every part works, the business rules baked into the code, and the conventions to follow when changing it.

> **Note for the assistant reading this:** the person giving you this file is probably not a developer. Explain plans in plain language, ask business questions (what should happen, to whom, when) rather than technical ones, and keep to the conventions in [§10](#10-conventions-to-follow-when-adding-features). Never print, commit or move secrets from `api/core/config.yaml`.

---

## 1. What the project is

**Discovery** is a travel agency (Novosibirsk, amoCRM account `discoverynsk.amocrm.ru`). This project is a **Python backend service** that automates the first stage of selling a tour:

1. A potential client fills in a quiz in a chat bot (Telegram, VK or MAX). The bots are built on a third-party platform called **BotHunter**.
2. The quiz creates a **deal (lead)** in **amoCRM** (the agency's CRM).
3. This service picks the lead up and starts chatting with them as an AI sales manager named **"Надежда" (Nadezhda)**, powered by OpenAI **GPT-4o**. She confirms the trip parameters: country, departure city, dates, length, number of people.
4. Once the client confirms, the service asks a separate **selection-builder service** to search for real tours, and sends the client a **selection (подборка)** of tours.
5. Every message, in both directions, is copied into the amoCRM chat for the deal. Human managers see everything and can take over at any moment by writing from amoCRM.

Alongside this it also:
- sends follow-up and "ping" messages to leads who went quiet,
- sends **SMS** (via the **Plusofon** provider) when a deal enters certain CRM stages,
- creates leads from **"+" comments** in the agency's Telegram channel,
- watches messages (bots, WhatsApp/Telegram via **WhatCRM**, and an **email inbox**) for alarming keywords ("помогите", "задержка рейса", ...) and posts **alerts** to staff Telegram groups.

All user-facing text is in **Russian**.

---

## 2. Glossary

| Term | Meaning |
|---|---|
| **amoCRM / AMO** | The CRM. Has *deals/leads* (сделки), *contacts*, *notes* on deals, *pipelines* with *statuses* (stages), and a *Chat API* that shows conversations inside a deal. |
| **Lead / deal** | One sales opportunity in amoCRM. `amo_lead_id` / `amo_id` in code. |
| **Contact** | The person in amoCRM linked to a deal. Holds phone, Telegram/VK/MAX ids. |
| **Source** | Which messenger a lead uses: `"tg"` (Telegram), `"vk"` (VKontakte), `"max"` (MAX messenger). Almost every function takes `source`. |
| **BotHunter** | External chatbot platform running the quiz bots. Sends webhooks to this service. |
| **Selection (подборка)** | A message with a list of real tours matching the client's parameters, built by the external service at `discovery-amo.ru/build_selection`. |
| **Preselection message** | "Searching, I'll send it in the next message..." sent just before a selection is built. |
| **Postselection message** | Menu/reminder sent ~10 s after a selection. |
| **Confirmed** | GPT's yes/no verdict on whether the client has confirmed parameters and a selection should be built now. |
| **Note (примечание)** | Text attached to an amoCRM deal. Used heavily: as quiz data input, as manager-facing status messages, and as "already done" markers. |
| **WhatCRM** | A third-party service connecting managers' own WhatsApp/Telegram accounts. This service only listens to it for alert keywords. |
| **Plusofon** | SMS provider. |
| **Worker URL** | A proxy in front of the Telegram Bot API (Telegram is reached through it, not directly). |

---

## 3. Tech stack and runtime

- **Python 3**, fully **async** (asyncio).
- **FastAPI** + **uvicorn**: HTTP server on port **8080**, entry point [main.py](main.py).
- **aiohttp**: outgoing HTTP calls (amoCRM, selection service, VK, MAX, Plusofon).
- **aiogram 3**: Telegram Bot API client.
- **openai** SDK: GPT-4o, JSON response mode, `max_tokens=200`.
- **PostgreSQL** via **SQLAlchemy 2 (async) + asyncpg**.
- **APScheduler**: periodic jobs inside the same process.
- **imaplib**: reading the email inbox.
- Config in **YAML** (`api/core/config.yaml`).
- Deployed on a Linux server at `/root/discovery_amo`; [start.sh](start.sh) activates the venv, kills the old process, and runs `python main.py`.
- Logs: `logs/info.log` (main) and `logs/whatcrm_info.log` (WhatCRM webhooks).

When the app starts ([main.py](main.py) `lifespan`):
1. Opens the shared HTTP session.
2. Starts a background task that **long-polls** the Telegram channel-comments bot.
3. Starts the **scheduler** (follow-ups, confirmation timeouts, email alerts).

On shutdown it stops polling, cancels all per-user workers, closes sessions and stops the scheduler.

---

## 4. Folder map

```
main.py                         App startup/shutdown, Telegram channel-comments polling loop
start.sh                        Production launch script
api/
  router.py                     All HTTP endpoints (webhooks) → hand off to services
  core/
    config.yaml                 SECRETS + GPT prompt + all message texts (gitignored)
    dependencies.py             Creates every shared object once; loads message texts from config
    email_uid.txt               Last processed email UID (state file)
    tg_comments_offset.txt      Last processed Telegram update id (state file, created at runtime)
  services/
    bothunter_webhook_service.py  ★ Core: AI conversation + selection logic
    user_queues.py                Per-user message batching queue + worker
    confirmation_timeout_service.py  1-hour "no reply" auto-action
    confirmation_timeout_state.py    Helper to cancel that pending action
    amo_tg_webhook_service.py     Manager writes in amoCRM → message to Telegram lead
    amo_vk_webhook_service.py     same, for VK
    amo_max_webhook_service.py    same, for MAX
    amo_events_service.py         amoCRM stage change → send SMS
    tg_channel_comments_service.py "+" under channel post → create lead
    whatcrm_service.py            WhatCRM messages → keyword alerts
    email_alert_service.py        Email inbox → keyword alerts
amo/
  amo_manager.py                amoCRM REST + Chat API client
  followup_service.py           Scheduled follow-up / ping / not-responding messages
chatgpt/
  chatgpt_manager.py            OpenAI wrapper (builds messages, sends, parses JSON)
messanger_manager/
  messanger_manager.py          Single "send to lead" entry point for tg/vk/max + greeting text builder
  exceptions.py                 BotBlockedError / ChatNotFoundError / MessengerError
  telegram_manager/             Telegram sender with retries
  vk_manager/                   VK sender
  max_manager/                  MAX sender
  plusofon_manager/             SMS sender + SMS error classification (sms_errors.py)
  telegram_alert_manager/       Staff alert bot + ALL alert keyword lists
pg/
  models.py                     Database table definitions
  postgresql_manager.py         Database queries
utils/
  config_reader.py, logging_configurator.py, session_manager.py (HTTP with retries + long job polling),
  job_scheduler.py (registers periodic jobs), selection_params.py, task_logging.py
tests/                          unittest tests (gitignored)
instructions.txt                Copy of the GPT prompt, for reference (gitignored)
WEBHOOKS.md                     amoCRM docs on digital-pipeline webhooks (Russian)
```

**Gitignored, so not in the repo:** `config.yaml`, `tests/`, `logs/`, `instructions.txt`, all `*.md` files (this one too), `*_example.txt`.

---

## 5. External systems and how we talk to them

| System | Direction | How |
|---|---|---|
| **BotHunter** | → us | `POST /bothunter` (JSON): `quiz_submitted` and `new_message` events. Also `POST /lead_id` (lookup). |
| **amoCRM REST API** (`AMO_BASE_URL`) | us → | Bearer token, one per source (tg/vk/max). Leads, contacts, links, notes, moving deals. |
| **amoCRM Chat API** (`AMO_CHAT_BASE_URL`) | us → | HMAC-signed requests (`prepare_headers`), one scope id, bot id and secret per source. Create chat, import messages, set delivery status, read chat history. |
| **amoCRM Chat webhooks** | → us | `POST /telegram_amo/{scope}`, `/vk_amo/{scope}`, `/max_amo/{scope}` when a manager writes in a deal's chat. |
| **amoCRM digital pipeline webhooks** | → us | `POST /amo_events` (form-encoded) when a deal is added or changes stage. |
| **Selection service** `discovery-amo.ru` | us → | `/get_params` turns quiz text into structured params (sync, 30 s). `/build_selection` is an async job: start → poll `status_update` every 10 s (202 = still running) → fetch `result`; up to 300 s. |
| **OpenAI** | us → | GPT-4o chat completions, JSON mode. |
| **Telegram Bot API** (via `WORKER_URL` proxy) | us → / → us | Three bots: lead bot (sending), alert bot, channel-comments bot (long-polling). |
| **VK API** `messages.send` v5.199 | us → | Community token. |
| **MAX API** `platform-api.max.ru` | us → | Bot token. |
| **Plusofon** | us → | SMS. Either directly to `restapi.plusofon.ru` with a bearer token, or via an optional relay (`PLUSOFON_BASE_URL` + `X-Relay-Token`). |
| **WhatCRM** | → us | `POST /whatcrm_telegram`, `/whatcrm_whatsapp`, `/whatcrm_max` (last one only logged). |
| **Email (IMAP)** | us → | Polls INBOX read-only. |

All webhooks **answer `ok` immediately** and do the work in a background task, because senders retry or penalise slow or failed responses.

---

## 6. amoCRM setup the code depends on (hard-coded IDs)

Main sales pipeline **`9280266`**:

| Status id | Name in code | Meaning |
|---|---|---|
| `74461334` | `STATUS_NOT_PROCESSED` / `"not processed"` | New lead, bot may talk |
| `74461338` | `STATUS_PROCESSED_BY_BOT` / `"processed by bot"` | Bot has sent a selection, bot may still talk |
| `74710254` | `STATUS_IN_PROGRESS` | A human manager is working on it, **bot stays silent** |
| `74710270` | `"not responding"` | Client went silent. Gets the 72 h nudge and the "not answering" SMS |

The **bot only ever talks to leads in the first two statuses** (`ELIGIBLE_STATUS_IDS`), and re-checks the live status right before sending.

Reactivation pipeline **`10216830`**, status **`80884542`**: triggers the reactivation SMS.

These IDs live in [amo/amo_manager.py](amo/amo_manager.py) (`PIPELINE_ID`, `STATUS_IDS`), [bothunter_webhook_service.py](api/services/bothunter_webhook_service.py), [amo_events_service.py](api/services/amo_events_service.py) (`SMS_RULES`), and as literals in `amo_*_webhook_service.py` and `tg_channel_comments_service.py`.

**Deal name markers** change behaviour:
- `"лид с рассылки"` (from a mailing) → the bot ignores the lead completely.
- `"лид из комментов"` (from channel comments) → skipped by the not-responding nudge.

---

## 7. Main flows in detail

### 7.1 New lead from the quiz (`quiz_submitted`)
File: [bothunter_webhook_service.py](api/services/bothunter_webhook_service.py) → `process_webhook_bothunter`

1. BotHunter posts `{event_type: "quiz_submitted", user_name, chat_id, user_id, phone_number, lead_name, source}`.
2. Fetch all deals in "not processed" and "processed by bot" (with contact phone and messenger ids).
3. **Match** the BotHunter user to a deal by phone or Telegram/VK/MAX user id (`_match_deal`). No match, or a mailing lead → stop.
4. Read the deal's **first note**, which holds the quiz answers as text.
5. If the lead isn't in the DB yet: create an amoCRM chat, insert a row into `amo.bothunter_leads`, link the chat to the contact.
6. Send the note text to `/get_params` → structured params (`country, regions, departure, date_from, date_to, nights_from, nights_to, adults, adults_more_than_n`).
7. Build the **greeting** (`MessangerManager.construct_greeting_message`): lists understood params and asks "is it all correct?". If a param is missing, it asks for the first missing one. It always asks for the client's name.
8. **Before sending**, store a pending **confirmation timeout** (params plus quiz text) in the DB, so a very fast reply can cancel it.
9. Send the greeting and mirror it into amoCRM. If the send fails, cancel the timeout.

### 7.2 Client replies (`new_message`), the AI conversation
Files: [user_queues.py](api/services/user_queues.py), then `process_webhook_bothunter`

1. Each incoming message first **cancels any pending confirmation timeout** for that chat.
2. Messages go into a **per-user queue**. A worker collects everything the user sends within **40 s** (max 20 messages) and processes it as **one batch**, so "Hi" + "Turkey" + "2 adults" become one turn. The worker exits after 5 min idle. Each worker has its own OpenAI client.
3. For the batch:
   - Import every incoming message into the amoCRM chat.
   - Check each for **alert keywords** and send a staff alert if one matches (see §7.7).
   - Re-match the deal; re-check it's still in an eligible status, otherwise stop.
   - If the lead was **awaiting a phone number**, try to extract one (Russian formats → `7XXXXXXXXXX`). If found, save it to the contact and resume the selection.
   - **24 h limit:** if the last selection was more than 24 h ago, reset the counter. Otherwise, if 3 or more selections were already sent, send the "limit exceeded" message, move the deal to *In progress* (hand-off to a human) and stop.
4. Load the **amoCRM chat history** (last 50 messages) and turn it into a GPT conversation:
   - client messages → `user`; bot messages → `assistant` as JSON `{"next_message": ..., "confirmed": 0|1}`;
   - long past selections are replaced with the placeholder `[отправлена подборка туров]`, and "will send next message" promises with `[обещание прислать подборку следующим сообщением]`, so GPT doesn't copy them verbatim;
   - error messages are dropped.
   The same history (plain text + the word `минималка`) becomes the input for the selection builder.
5. Ask GPT. The system prompt = `CHATGPT_PERSONALITY` + `CHATGPT_INSTRUCTIONS_BOTHUNTER` from config (a long Russian rulebook deciding `confirmed` by what the bot's last message asked). The reply is `{next_message, confirmed}`. A bad or failed reply sends `TELEGRAM_ERROR_MESSAGE`.
6. **If `confirmed = 1`:**
   - If this is **not the first** selection and amoCRM says the contact **has no phone**, set `awaiting_phone_for_selection`, send `TELEGRAM_PHONE_REQUIRED_FOR_NEXT_SELECTION_MESSAGE` and stop.
   - Send the preselection message (GPT's text, or the configured `TELEGRAM_PRESELECTION_MESSAGE_1` for the first selection / `_2` for later ones).
   - `build_and_deliver_selection` → see 7.3.
   - On selection-service failure, send `TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE` (if still allowed).
7. **If `confirmed = 0`:** send GPT's reply. **Safety net:** if the reply promises a selection ("следующим сообщением", "вот подборка туров", ...) but `confirmed=0`, it is *not sent*, because nothing would follow.

### 7.3 Building and delivering a selection
`build_and_deliver_selection` → `_deliver_selection`

1. `session_manager.run_job("https://discovery-amo.ru/build_selection", {"type": "get_selection", "text": ...}, timeout=300)`.
2. Re-read the deal's live status.
3. If the request includes children and the deal has no note containing "ДЕТИ", add a note with their count and ages.
4. **Empty result:** send `TELEGRAM_INVALID_DEPARTURE_MESSAGE` (reason `NO_TOURS_FROM_DEPARTURE`) or `TELEGRAM_EMPTY_SELECTION_MESSAGE`, then move the deal to *In progress*.
5. If the people count was "N or more", append a line saying which count was used.
6. Send the selection → increment `selections_num`, set `selection_last_timestamp`, `has_received_selection=true` → mirror into amoCRM → if the deal was *Not processed*, move it to *Processed by bot*.
7. Wait 10 s → send the postselection message (`TELEGRAM_POSTSELECTION_MESSAGE_1` after the first selection, `_2` otherwise).

`may_continue` is an optional callback checked between steps. The timeout job uses it to abort if the client or a manager replied meanwhile.

### 7.4 Confirmation timeout (client didn't answer the greeting within 1 hour)
Files: [confirmation_timeout_service.py](api/services/confirmation_timeout_service.py), [postgresql_manager.py](pg/postgresql_manager.py). Runs every **5 min**.

- Atomically **claims** due rows (`pending`, requested ≥60 min ago, attempts < 3) → `processing`. It uses `FOR UPDATE SKIP LOCKED`, so it is safe with several app instances.
- Skips if the lead is blocked or no longer *Not processed*.
- **All params known:** send `TELEGRAM_PRESELECTION_MESSAGE_AUTO` (first attempt only) → build and deliver the selection automatically.
- **Params missing:** send `TELEGRAM_CONFIRMATION_TIMEOUT_REMINDER`.
- Failure → back to `pending` for a retry (5 min later), `failed` after 3 attempts.
- **Cancelled** (`cancelled`) whenever the client writes or a manager writes from amoCRM.
- States: `pending → processing → completed | pending(retry) | failed | cancelled`.

### 7.5 Manager writes from amoCRM
Files: `amo_tg_webhook_service.py`, `amo_vk_webhook_service.py`, `amo_max_webhook_service.py`

1. amoCRM calls `/telegram_amo/{scope_id}` (or vk/max) with the chat id and text.
2. Find the lead by `amo_chat_id`; cancel any pending confirmation timeout.
3. Send the text to the client in their messenger; mark the message *delivered* in amoCRM.
4. If the deal is in *Not processed* or *Processed by bot*, move it to **In progress** (a human took over, so the bot goes quiet).
5. If undeliverable: mark the message as an error in amoCRM, add a note to the deal, set `blocked=true` in the DB. Exception: Telegram "chat not found" (e.g. comment leads who never opened the bot) doesn't set the blocked flag, and the error tells the manager to write via WhatCRM.

### 7.6 Scheduled follow-ups
File: [amo/followup_service.py](amo/followup_service.py). Every **10 min**.

- **Price follow-up** (`TELEGRAM_PRICE_FOLLOWUP_MESSAGE`): leads in *Processed by bot* whose last chat message is from the bot, ≥ **3 h** old, who received ≥1 selection and aren't blocked. Skipped if the last bot message contained a personal promo code. Sent once (`price_followup_sent`).
- **Ping-1** (`TELEGRAM_PING_1_MESSAGE`): same leads, sent once during **08:00–08:59 server time** (GMT+3) (`ping_1_sent`).
- **Not responding** (`TELEGRAM_NOT_RESPONDING_MESSAGE`): leads in *Not responding* with no chat activity for **72 h**, not comment leads. Sent once (`not_responding_message_sent`).

Each send goes to the messenger, then sets the DB flag, then is mirrored into amoCRM. If the bot is blocked, a note is added and `blocked=true` is set.

### 7.7 Alerts to staff
- **Keyword lists:** [telegram_alert_manager.py](messanger_manager/telegram_alert_manager/telegram_alert_manager.py), three groups checked in order:
  1. **Tourist problems**: urgent ("помогите", "sos"...), hotel, flight, baggage, transfer, documents, other.
  2. **Hotel request**: the lead asks for a specific hotel.
  3. **Booking intent**: "готовы бронировать", "подтверждаем бронь"...
  Matching is case-insensitive and whole-word, and the longest phrase wins.
- **Where alerts come from:** BotHunter incoming messages, WhatCRM Telegram/WhatsApp messages (for these the deal is found by searching amoCRM contacts by phone or username), and email.
- **Alert format:** category, link to the amoCRM deal, source, sender, matched flag, message text. It goes to `TELEGRAM_ALERT_CHAT_ID` plus the test chat.
- **Email** ([email_alert_service.py](api/services/email_alert_service.py), every 5 min): reads new mail by UID (state in `email_uid.txt`; the first run only sets a baseline). It only processes senders on a whitelist and skips excluded subjects. It matches subject+body against `EMAIL_FLAGS` (flight change, tour/hotel change, financial, urgent) and posts to `TELEGRAM_EMAIL_ALERT_CHAT_ID` plus the test chat.

### 7.8 SMS on CRM stage changes
File: [amo_events_service.py](api/services/amo_events_service.py)

amoCRM posts to `/amo_events` (form-encoded `leads[status][0][id]=...`, `leads[add][...]`). Each event is matched against `SMS_RULES`:

| Rule | Pipeline / status | Events | Text | "Sent" note |
|---|---|---|---|---|
| not answering | `9280266` / `74710270` | status | `SMS_TEXT_ON_NOT_ANSWERING` | `AMO_SMS_NOT_ANSWERING_SENT_NOTE` |
| reactivation | `10216830` / `80884542` | add, status | `SMS_TEXT_ON_REACTIVATION` | `AMO_SMS_REACTIVATION_SENT_NOTE` |

Per lead:
1. If a "sent" note already exists, don't send again. **Deduplication works through notes**, so moving the deal back and forth doesn't resend.
2. Get the phone from the contact. If there's none, add the `AMO_SMS_NO_PHONE_NOTE` note.
3. **Sender number:** read from a custom field (`SMS_SENDER_FIELD_ID`) on a special "SMS settings" deal (`SMS_SETTINGS_LEAD_ID`) on every send, so staff can change it without a developer. The fallback is `PLUSOFON_NUMBER_ID`.
4. Send via Plusofon.
   - **Success:** add the "sent" note.
   - **Failure:** add `AMO_SMS_FAILED_NOTE` plus a plain-Russian explanation of what broke. Errors are classified in [sms_errors.py](messanger_manager/plusofon_manager/sms_errors.py) as sender number, recipient number, text, relay, provider access/busy/failed, or unknown. Wording can be overridden via `AMO_SMS_FAILED_REASONS`.
   - A failure note must never contain a "sent" marker, otherwise retries would be blocked.

### 7.9 Leads from Telegram channel comments
Files: [main.py](main.py) (polling loop), [tg_channel_comments_service.py](api/services/tg_channel_comments_service.py)

If someone replies exactly **`+`** to a post in the channel's discussion chat (`TELEGRAM_COMMENTS_CHAT_ID`):
1. Create a deal "Лид из комментов из канала — {name}", a contact (with @username) and an amoCRM chat, then save to the DB (`chat_id = user_id`).
2. Add notes: the post text, and an instruction for managers on how to write first (via the nickname, or by phone if there's no username).
3. Import the "+" into the chat and put the deal in *Not processed*.
The bot itself does **not** message these people, since Telegram doesn't allow a bot to start a chat.

### 7.10 `/lead_id` lookup
BotHunter (VK) sends `{full_name}`. The endpoint returns `{lead_id, contact_id}` of the *Not processed* VK deal whose contact has that name, or zeros. It answers synchronously.

---

## 8. Database

PostgreSQL, schema **`amo`**, table **`bothunter_leads`**: one row per bot conversation. Defined in [pg/models.py](pg/models.py). Columns are added by hand (there is no migration tool); new columns need a SQL `ALTER TABLE` on the server **and** a line in `models.py`.

| Column | Purpose |
|---|---|
| `id` | Primary key |
| `chat_id`, `user_id` | Messenger chat/user id (main lookup key is `chat_id`) |
| `user_name`, `phone_number`, `lead_name` | From BotHunter |
| `source` | `tg` / `vk` / `max` |
| `amo_lead_id`, `contact_id`, `amo_chat_id` | amoCRM links |
| `selections_num`, `selection_last_timestamp` | Selections in the current 24 h window (limit 3) |
| `has_received_selection` | Ever got a selection (never reset) |
| `blocked` | Client blocked the bot |
| `awaiting_phone_for_selection` | Waiting for a phone before the next selection |
| `price_followup_sent`, `ping_1_sent`, `not_responding_message_sent` | One-time follow-up flags |
| `confirmation_requested_at`, `confirmation_params` (JSONB), `confirmation_selection_input`, `confirmation_timeout_status`, `confirmation_timeout_claimed_at`, `confirmation_timeout_attempts`, `confirmation_timeout_last_error` | 1-hour confirmation timeout job state |

Other tables in `models.py` (`telegram.*`, `whatsapp.*`, `public.countries`) are legacy and unused by the current flows.

DB methods: `select_amo_lead`, `insert_amo_lead`, `update_amo_lead(condition, values)` (returns the updated row or None), `cancel_confirmation_timeout`, `claim_due_confirmation_timeouts`, `finish_confirmation_timeout`. DB errors are raised as `RuntimeError`.

---

## 9. Configuration (`api/core/config.yaml`)

Not in git; holds secrets. Loaded once in [dependencies.py](api/core/dependencies.py). **Nearly all text the bot sends lives here**, so many "change the wording" requests are config edits only, not code changes.

Key groups (names only):
- **GPT:** `ORG_KEY_CHATGPT`, `API_KEY_CHATGPT`, `CHATGPT_PERSONALITY`, `CHATGPT_INSTRUCTIONS_BOTHUNTER` (the rulebook; a reference copy is in `instructions.txt`).
- **amoCRM:** `AMO_BASE_URL`, `AMO_CHAT_BASE_URL`, `TOKEN_AMO_{TELEGRAM,VK,MAX}`, `AMO_CHAT_SCOPE_ID_*`, `AMO_CHAT_BOT_ID_*`, `AMO_CHAT_SECRET_*`.
- **Messengers:** `BOTHUNTER_TELEGRAM_TOKEN`, `BOTHUNTER_VK_TOKEN`, `BOTHUNTER_MAX_TOKEN`, `WORKER_URL`, `TELEGRAM_COMMENTS_BOT_TOKEN`, `TELEGRAM_COMMENTS_CHAT_ID`.
- **Alerts:** `TELEGRAM_ALERT_BOT_TOKEN`, `TELEGRAM_ALERT_CHAT_ID`, `TELEGRAM_ALERT_CHAT_ID_TEST`, `TELEGRAM_EMAIL_ALERT_CHAT_ID`, `EMAIL_IMAP_HOST`, `EMAIL_IMAP_PORT`, `EMAIL_USER`, `EMAIL_PASSWORD`.
- **SMS:** `PLUSOFON_API_TOKEN`, `PLUSOFON_NUMBER_ID`, optional `PLUSOFON_BASE_URL` + `PLUSOFON_RELAY_TOKEN`, optional `SMS_SETTINGS_LEAD_ID`, `SMS_SENDER_FIELD_ID`, `SMS_TEXT_ON_NOT_ANSWERING`, `SMS_TEXT_ON_REACTIVATION`.
- **DB / logs:** `DATABASE_URL`, `LOG_REL_PATH`.
- **Message texts to leads:** `TELEGRAM_ERROR_MESSAGE`, `TELEGRAM_PRESELECTION_MESSAGE_1/_2/_AUTO`, `TELEGRAM_POSTSELECTION_MESSAGE_1/_2`, `TELEGRAM_PRICE_FOLLOWUP_MESSAGE`, `TELEGRAM_PING_1_MESSAGE`, `TELEGRAM_NOT_RESPONDING_MESSAGE`, `TELEGRAM_LIMIT_EXCEEDED_MESSAGE`, `TELEGRAM_EMPTY_SELECTION_MESSAGE`, `TELEGRAM_INVALID_DEPARTURE_MESSAGE`, `TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE`, `TELEGRAM_PHONE_REQUIRED_FOR_NEXT_SELECTION_MESSAGE`, `TELEGRAM_CONFIRMATION_TIMEOUT_REMINDER`. Despite the `TELEGRAM_` prefix these are used for VK and MAX too.
- **Notes for managers in amoCRM:** `AMO_TELEGRAM_BOT_BLOCKED_NOTE`, `AMO_VK_BOT_BLOCKED_NOTE`, `AMO_MAX_BOT_BLOCKED_NOTE`, `AMO_TELEGRAM_CHAT_NOT_FOUND_NOTE`, `AMO_SMS_*_NOTE`, `AMO_SMS_FAILED_REASONS`.

New optional keys are read with `config.get(...)`, so code can be deployed before the config is updated.

Not in config (hard-coded): the greeting template (in `messanger_manager.py`), alert keyword lists, email flags/whitelist, status/pipeline IDs, timings (§11), the `discovery-amo.ru` URLs, and `TEST_USERS` in `dependencies.py`.

---

## 10. Conventions to follow when adding features

**Where code goes**
- New webhook → endpoint in [api/router.py](api/router.py) that parses the body, logs it, **schedules a background task and returns `ok` at once**. Logic goes in a new `api/services/<name>_service.py`.
- New periodic job → async function in a service, registered in [utils/job_scheduler.py](utils/job_scheduler.py) with `max_instances=1, coalesce=True`.
- New external API → a manager class (like `VkManager`, `PlusofonManager`), created once in [dependencies.py](api/core/dependencies.py) and imported from there.
- New config value / message text → add to `config.yaml`, expose as a constant in `dependencies.py` (use `config.get` if optional).
- New per-lead state → a column in `amo.bothunter_leads` (SQL on the server + `models.py`).

**Behaviour patterns to reuse**
- **Sending to a lead:** use `_send_and_mirror(ctx, text, description)` in bothunter_webhook_service. It sends, handles blocked/timeout, and copies into amoCRM. Outside that file, follow `_send_scheduled_message` in followup_service. Every message sent to a lead **must also be imported into the amoCRM chat** (`import_message` + `change_delivery_status("delivered")`), otherwise managers and GPT won't see it.
- **Before messaging a lead, check the live deal status** (`_current_status_id` / `_may_still_message`). Never message leads that a human has taken over (*In progress*).
- **Blocked users:** catch `BotBlockedError` / `UndeliverableError` from `messanger_manager.send_message`, add the `AMO_BOT_BLOCKED_NOTES[source]` note, and set `blocked=True`.
- **One-time actions** are guarded by a DB boolean flag, or by an amoCRM note marker (SMS).
- **Anything that tells a manager something** → `amo_manager.create_note(source, "leads", lead_id, text)` in Russian, worded for a non-technical manager.
- **Background task entry points** are decorated with `@log_task_exceptions(logger)` so errors reach `info.log`.
- **amoCRM calls** need a `source` (`"tg"`, `"vk"`, `"max"`). For account-wide reads any token works, and the code uses `"tg"`.
- **Logging:** `logger.info/warning/error` with f-strings including `chat_id`/`amo_id`/`user_id`. Log every external response.
- **Code style:** type hints, comments that explain *why*, Russian only in user-facing strings.

**Things to be careful with**
- The GPT prompt and the history rebuilding are tightly coupled: phrases like "следующим сообщением", "вот подборка туров", "ищу. ниже отправлю", "буду ждать от вас обратной связи" are matched in code. Changing those texts in config can break the logic.
- amoCRM rate-limits (429). `get_deals_by_status_safe` retries; avoid calling it in loops.
- Chat history is limited to the last 50 messages.
- The per-user queue lives in memory: a restart loses messages still waiting in a 40 s batch.
- Times: follow-up hours use server local time (GMT+3); DB timestamps are timezone-aware UTC.

---

## 11. Key numbers

| What | Value | Where |
|---|---|---|
| Message batching window | 40 s, max 20 msgs | `user_queues.py` |
| Worker idle shutdown | 300 s | `user_queues.py` |
| Selections limit | 3 per 24 h, then hand-off to a human | `bothunter_webhook_service.py` |
| Selection build timeout | 300 s, polled every 10 s | `build_and_deliver_selection` |
| Postselection delay | 10 s | `_deliver_selection` |
| Confirmation timeout | 60 min; job every 5 min; 3 attempts; retry after 5 min | `confirmation_timeout_service.py` |
| Price follow-up | 3 h after the bot's last message | `followup_service.py` |
| Ping-1 | 08:00–08:59 | `followup_service.py` |
| Not-responding nudge | 72 h silence | `followup_service.py` |
| Follow-up job interval | 10 min | `job_scheduler.py` |
| Email check | every 5 min | `job_scheduler.py` |
| GPT | gpt-4o, JSON, 200 tokens | `chatgpt_manager.py` |

---

## 12. Testing and running

- Tests: `python -m unittest discover tests` (currently only `tests/test_selection_params.py`, covering param completeness and the greeting text). The `tests/` folder is gitignored.
- Run locally: `python main.py` (needs a full `config.yaml`, database access and network access to all services). There is no staging environment. `TEST_USERS` and the `*_TEST` alert chat are used for testing on production.
- Deploy: copy the code to the server at `/root/discovery_amo` and run `start.sh`.

---

## 13. How to ask for a new feature (template for a non-technical user)

When asking the assistant for something new, describe:
1. **Trigger:** what starts it (a client message, a deal moving to a stage, a time of day, a manager action, an email...).
2. **Who:** which leads (which messenger, which pipeline/stage, new or existing).
3. **What should happen:** the message text (in Russian), the CRM changes (move stage, add a note), alerts.
4. **When it should *not* happen:** blocked users, leads a manager is handling, repeats.
5. **What managers should see in amoCRM** afterwards.

The assistant should then say which files change, what new config keys or DB columns are needed (with the SQL), and what to check after deploying.
