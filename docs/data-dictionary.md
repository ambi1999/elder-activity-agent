# Data dictionary

Every table and column in the database, with what it holds. **Generated, don't edit:** the
descriptions are `COMMENT ON` statements in the migrations (`migrations/versions/`), and this page is
rebuilt from a migrated database with `uv run --env-file .env python scripts/make_data_dictionary.py`.
`tests/test_data_dictionary.py` fails if a table or column has no description or this page is out of date.

Times are UTC unless a description says otherwise; the web app shows them in each person's time zone.
**Required** means the column can't be empty.

| Table | What one row is |
|---|---|
| [admin_events](#admin-events) | Everything an admin did to a household (ADR 0032). Rows are only added, never changed. |
| [admin_settings](#admin-settings) | Settings an admin changes on Admin, Settings: the default people limits (ADR 0045). |
| [alert_contacts](#alert-contacts) | Who is told about a household's alerts, and how (ADR 0026). A contact gets messages once confirmed. |
| [alert_deliveries](#alert-deliveries) | Every message for an alert: sent, deferred (quiet time) or failed. Used to resend and retry. |
| [alert_settings](#alert-settings) | When to raise alerts for one person. A person without a row uses the defaults in config/settings.toml. |
| [alerts](#alerts) | One row per alert, from open through acknowledged to resolved. At most one unresolved alert per person and rule. |
| [device_events](#device-events) | Changes reported by a phone: the screen turning on or off, the phone being unlocked, and the kind of activity it detects. |
| [devices](#devices) | A phone that sends data, linked to one person. Only a hash of its token is stored (ADR 0011). |
| [households](#households) | A family or care group. Everything else (people, phones, contacts, members) belongs to one household. |
| [ingested_batches](#ingested-batches) | Batches already processed, so a batch a phone sends twice is stored once (EA-FR-ING-005). |
| [members](#members) | Which households a user belongs to, and their role there. A nurse can belong to many (ADR 0028). |
| [minute_summary](#minute-summary) | One row per phone per minute, combining light, motion and battery. Totals and counts are stored instead of averages, so a minute that arrives in several batches stays exact (ADR 0013). |
| [people](#people) | A person being looked after. They never sign in; their phone sends data for them (ADR 0024). |
| [sessions](#sessions) | Who is signed in, one row per browser. Deleting a row signs that browser out. |
| [signin_links](#signin-links) | One-time sign-in links sent by email. Only a hash of each link's token is stored. |
| [step_readings](#step-readings) | The phone's step counter, as raw running totals. Steps per minute or hour are worked out in queries. |
| [users](#users) | People who sign in to the web app (family members, nurses), by email address only (ADR 0025). |

## admin_events

Everything an admin did to a household (ADR 0032). Rows are only added, never changed.

| Column | Type | Required | Description |
|---|---|---|---|
| `id` | uuid | yes | Event ID. |
| `household_id` | uuid | no | The household the action was about. Empty if it has since been deleted. |
| `household_name` | text | yes | The household's name at the time, kept if the household is deleted. |
| `admin_email` | text | yes | Email address of the admin who did it. |
| `action` | text | yes | created, paid_until, stopped, resumed, left, rejoined, deleted, review_signin or limit. |
| `detail` | text | yes | What changed, such as the new paid-until date. |
| `note` | text | yes | The admin's reason, such as paid $5 by bank transfer on 1 Dec. |
| `created_at` | timestamp with time zone | yes | When it happened. |

## admin_settings

Settings an admin changes on Admin, Settings: the default people limits (ADR 0045).

| Column | Type | Required | Description |
|---|---|---|---|
| `key` | text | yes | family_people_limit or care_team_people_limit. |
| `value` | integer | yes | The setting's value: a number of people, 1 to 200. |
| `changed_at` | timestamp with time zone | no | When an admin last changed it. |
| `changed_by` | text | no | Email address of the admin who last changed it. |
| `note` | text | no | The admin's note for that change. |

## alert_contacts

Who is told about a household's alerts, and how (ADR 0026). A contact gets messages once confirmed.

| Column | Type | Required | Description |
|---|---|---|---|
| `id` | uuid | yes | Contact ID. |
| `household_id` | uuid | yes | The household whose alerts this contact receives. |
| `display_name` | text | yes | The contact's name as shown in messages and the web app, such as Daughter. |
| `channel` | text | yes | email, telegram, or push (notifications on a member's phone, ADR 0043). |
| `address` | text | no | The email address, the Telegram chat ID once the contact has pressed Start, or for push the push service's address for the phone. |
| `confirmed_at` | timestamp with time zone | no | When the contact confirmed the address. Empty until then; no messages are sent before. |
| `link_token_hash` | text | no | Hash of the one-time link that confirms the address or links the Telegram chat. |
| `link_expires_at` | timestamp with time zone | no | When that link stops working. |
| `quiet_from` | time without time zone | no | Start of the contact's quiet time, local time in the person's time zone. Messages wait until it ends. |
| `quiet_to` | time without time zone | no | End of the contact's quiet time. Set together with quiet_from, or neither. |
| `created_at` | timestamp with time zone | yes | When the contact was added. |
| `user_id` | uuid | no | For push: the member whose phone this is. They turn it on and off themselves. |
| `push_p256dh` | text | no | For push: the phone browser's public key, used to encrypt each notification. |
| `push_auth` | text | no | For push: the phone browser's secret, used with push_p256dh. |
| `push_level` | text | no | For push: urgent (sound and a strong vibration, sent as high priority), normal, or quiet (no sound). |
| `push_label` | text | no | For push: which phone, such as Android or iPhone, so a member with two phones can tell them apart. |

## alert_deliveries

Every message for an alert: sent, deferred (quiet time) or failed. Used to resend and retry.

| Column | Type | Required | Description |
|---|---|---|---|
| `id` | uuid | yes | Delivery ID. |
| `alert_id` | uuid | yes | The alert this message is about. |
| `contact_id` | uuid | yes | Who the message was for. |
| `kind` | text | yes | opened, resend, acknowledged or resolved: which moment in the alert's life it reports. |
| `result` | text | yes | sent, deferred (waiting for the contact's quiet time to end) or failed. |
| `ack_token_hash` | text | no | Hash of the one-time I'm checking link in an email. Empty for other messages. |
| `created_at` | timestamp with time zone | yes | When the message was sent, deferred or failed. |

## alert_settings

When to raise alerts for one person. A person without a row uses the defaults in config/settings.toml.

| Column | Type | Required | Description |
|---|---|---|---|
| `person_id` | uuid | yes | The person these settings are for. |
| `waking_from` | time without time zone | yes | Start of the person's usual waking hours, local time. No-activity alerts only count time inside waking hours. |
| `waking_to` | time without time zone | yes | End of the person's usual waking hours, local time. |
| `inactive_hours` | smallint | yes | Hours of waking time without activity, while the phone is sending, before a no-activity alert. |
| `silent_hours` | smallint | yes | Hours without any data from the phone before a phone-not-sending alert. |
| `updated_at` | timestamp with time zone | yes | When these settings last changed. |

## alerts

One row per alert, from open through acknowledged to resolved. At most one unresolved alert per person and rule.

| Column | Type | Required | Description |
|---|---|---|---|
| `id` | uuid | yes | Alert ID. |
| `person_id` | uuid | yes | The person the alert is about. |
| `rule` | text | yes | Which rule raised it: inactivity (no activity) or phone_silent (phone not sending). |
| `status` | text | yes | open, acknowledged (someone is checking) or resolved. |
| `since` | timestamp with time zone | yes | What the rule saw: the last activity (inactivity) or the last data from the phone (phone_silent). |
| `explanation` | text | yes | The plain-words message sent to contacts. |
| `explained_by` | text | yes | Who wrote the explanation: llm (Gemini) or template (when the LLM wasn't used). |
| `opened_at` | timestamp with time zone | yes | When the alert was raised. |
| `acknowledged_at` | timestamp with time zone | no | When someone tapped I'm checking. |
| `acknowledged_by` | text | no | Name of who tapped I'm checking, as shown to the others. |
| `resolved_at` | timestamp with time zone | no | When the cause went away and the alert closed. |
| `resends` | smallint | yes | How many times the alert has been sent again because nobody acknowledged it. |

## device_events

Changes reported by a phone: the screen turning on or off, the phone being unlocked, and the kind of activity it detects.

| Column | Type | Required | Description |
|---|---|---|---|
| `device_id` | uuid | yes | The phone that reported the change. |
| `sensor` | text | yes | screen or activity. |
| `recorded_at` | timestamp with time zone | yes | When the change happened. |
| `value` | text | yes | For screen: on, off or unlocked (someone got past the lock screen; phones from 0.7.3). For activity: still, walking, running, on_bicycle, in_vehicle, tilting or unknown. |
| `confidence` | smallint | no | For activity: how sure the phone was, 0 to 100. Empty for screen. |

## devices

A phone that sends data, linked to one person. Only a hash of its token is stored (ADR 0011).

| Column | Type | Required | Description |
|---|---|---|---|
| `id` | uuid | yes | Device ID. |
| `name` | text | yes | A label for the phone, such as Mum's phone. |
| `timezone` | text | yes | Time zone given when the phone was registered (Sensor Logger adapter). Protocol v1 batches carry their own time zone. |
| `token_hash` | text | no | SHA-256 hash of the phone's device token. The token itself is never stored. |
| `created_at` | timestamp with time zone | yes | When the phone was added. |
| `last_seen_at` | timestamp with time zone | no | When the phone's last batch was accepted. Used for the phone-not-sending alert. |
| `revoked_at` | timestamp with time zone | no | When the phone was removed. Its token stops working from then on. |
| `person_id` | uuid | no | The person this phone belongs to. Empty only for phones registered before households. |
| `status` | text | yes | pending (setup code made, first upload not yet arrived), active, or revoked. |
| `pending_expires_at` | timestamp with time zone | no | For a pending phone: when its setup code stops working if no batch has arrived. Empty for other phones. |
| `setup_code_hash` | text | no | SHA-256 hash of the pending phone's one-time setup code (never the code). Empty once the code is used or replaced, and for phones added another way. |
| `added_by` | uuid | no | The user who added the phone; emailed when it connects. Empty for phones added from the command line or if the user was deleted. |

## households

A family or care group. Everything else (people, phones, contacts, members) belongs to one household.

| Column | Type | Required | Description |
|---|---|---|---|
| `id` | uuid | yes | Household ID. |
| `name` | text | yes | A label for the household, such as Family 1. Shown to its members only. |
| `created_at` | timestamp with time zone | yes | When the household was created. |
| `status` | text | yes | active, or stopped by an admin (for example, not paid): members can still look, but nothing can be changed and no alerts are sent. |
| `paid_until` | date | no | Last day the household has paid for, entered by an admin after a payment. A record only: nothing stops automatically. Empty if never entered. |
| `left_on` | date | no | Day an admin recorded that the household left the service (it is also stopped). Its information is deleted privacy.delete_after_left_days later. Empty while it is a customer. |
| `demo` | boolean | yes | True for a demo household the admin made with sample data, to show the web app (ADR 0039). The alert check skips it. |
| `kind` | text | yes | family, or care_team for a home care provider's nurses: the same pages, other words. |
| `people_limit` | integer | yes | How many people it can look after (1 to 200). Set by an admin. |

## ingested_batches

Batches already processed, so a batch a phone sends twice is stored once (EA-FR-ING-005).

| Column | Type | Required | Description |
|---|---|---|---|
| `device_id` | uuid | yes | The phone that sent the batch. |
| `session_id` | text | yes | The phone's recording session the batch belongs to. |
| `batch_seq` | bigint | yes | The batch's number within its session. With device and session, identifies the batch. |
| `reading_count` | integer | yes | How many readings and summaries the batch contained, including ignored ones. |
| `received_at` | timestamp with time zone | yes | When the batch was accepted. |

## members

Which households a user belongs to, and their role there. A nurse can belong to many (ADR 0028).

| Column | Type | Required | Description |
|---|---|---|---|
| `user_id` | uuid | yes | The user. |
| `household_id` | uuid | yes | The household. |
| `role` | text | yes | owner (can change settings, phones, contacts and members) or viewer (can see and acknowledge alerts). |
| `created_at` | timestamp with time zone | yes | When the user was added to the household. |
| `invited_by` | uuid | no | Who added them: the admin who created the family, or the owner who invited them. Empty for members from before 13 Dec 2026, or if that user was deleted. |

## minute_summary

One row per phone per minute, combining light, motion and battery. Totals and counts are stored instead of averages, so a minute that arrives in several batches stays exact (ADR 0013).

| Column | Type | Required | Description |
|---|---|---|---|
| `device_id` | uuid | yes | The phone the readings came from. |
| `minute` | timestamp with time zone | yes | Start of the minute, in UTC. |
| `light_sum` | double precision | yes | Total of the light readings in this minute, in lux. Average = light_sum / light_samples. |
| `light_samples` | integer | yes | How many light readings were added together. |
| `light_max` | double precision | no | Brightest light reading in this minute, in lux. Empty when there were none. |
| `battery_level` | real | no | Battery charge from 0 to 1 (0.23 = 23%), from the newest battery reading in this minute. |
| `battery_charging` | boolean | no | Whether the phone was charging at that battery reading. |
| `battery_at` | timestamp with time zone | no | Exact time of that battery reading, so the newest one wins whatever the batch order. |
| `readings` | integer | yes | How many items from all sensors went into this minute. Shows how busy it was. |
| `updated_at` | timestamp with time zone | yes | When this row last changed. |
| `motion_sum` | double precision | yes | Total of the movement readings (acceleration without gravity, m/s²). Average = motion_sum / motion_samples. |
| `motion_samples` | integer | yes | How many movement readings were added together. |
| `motion_max` | double precision | no | Strongest movement reading in this minute, in m/s². Empty when there were none. |
| `light_min` | double precision | no | Darkest light reading in this minute, in lux. Empty when there were none, and for minutes stored before migration 0005. |
| `motion_min` | double precision | no | Smallest movement reading in this minute, in m/s². Empty when there were none, and for minutes stored before migration 0005. |

## people

A person being looked after. They never sign in; their phone sends data for them (ADR 0024).

| Column | Type | Required | Description |
|---|---|---|---|
| `id` | uuid | yes | Person ID. |
| `household_id` | uuid | yes | The household this person belongs to. Deleting the household deletes the person. |
| `display_name` | text | yes | A nickname, such as Mum, not a full name (ADR 0022). |
| `timezone` | text | yes | IANA time zone, such as Australia/Brisbane. Waking hours and daily views use it. |
| `created_at` | timestamp with time zone | yes | When the person was added. |
| `phone` | text | no | A phone number to call the person, as an owner typed it (tidied), such as 0412 345 678; optional. Shown to members and in alert emails and Telegram messages, never in phone notifications (ADR 0044). |

## sessions

Who is signed in, one row per browser. Deleting a row signs that browser out.

| Column | Type | Required | Description |
|---|---|---|---|
| `id_hash` | text | yes | Hash of the session cookie's value. The value itself is never stored. |
| `user_id` | uuid | yes | The signed-in user. |
| `csrf_token` | text | yes | Sent back in every form, so another site can't submit forms as this user. |
| `created_at` | timestamp with time zone | yes | When the user signed in on this browser. |
| `expires_at` | timestamp with time zone | yes | When the session ends and the user must sign in again. |

## signin_links

One-time sign-in links sent by email. Only a hash of each link's token is stored.

| Column | Type | Required | Description |
|---|---|---|---|
| `token_hash` | text | yes | Hash of the link's token, so a database leak can't be used to sign in. |
| `user_id` | uuid | yes | The user the link signs in. |
| `expires_at` | timestamp with time zone | yes | When the link stops working. |
| `used_at` | timestamp with time zone | no | When the link was used. A link works once. |
| `created_at` | timestamp with time zone | yes | When the link was made. |
| `code_hash` | text | no | SHA-256 hash of the user's ID and the email's 6-digit code (never the code). Empty for links made without a code. |
| `code_attempts` | integer | yes | Wrong codes typed while this link was valid; at web.signin_code_attempts its code stops working (the link still works). |

## step_readings

The phone's step counter, as raw running totals. Steps per minute or hour are worked out in queries.

| Column | Type | Required | Description |
|---|---|---|---|
| `device_id` | uuid | yes | The phone that counted the steps. |
| `session_id` | text | yes | The recording session. Totals restart at 0 in each session and when the phone restarts. |
| `recorded_at` | timestamp with time zone | yes | When the phone read its step counter. |
| `steps_total` | integer | yes | The counter's running total at that moment. Steps in a period = the increase. |

## users

People who sign in to the web app (family members, nurses), by email address only (ADR 0025).

| Column | Type | Required | Description |
|---|---|---|---|
| `id` | uuid | yes | User ID. |
| `email` | text | yes | Email address, stored in lower case. Sign-in links are sent here. |
| `display_name` | text | yes | Name shown to other members, such as Daughter. |
| `created_at` | timestamp with time zone | yes | When the user was invited. |
| `last_signin_at` | timestamp with time zone | no | When the user last signed in. Empty if never. |
| `terms_version` | text | no | Date of the terms and privacy policy the user last agreed to (app/legal.py TERMS_VERSION). Empty until they agree; asked again when it changes. |
| `terms_accepted_at` | timestamp with time zone | no | When the user agreed to that version. |
| `look` | text | no | How the web app looks for this user, chosen in Settings: clear, big, navy or classic. Empty: the site's default (web.look). |
