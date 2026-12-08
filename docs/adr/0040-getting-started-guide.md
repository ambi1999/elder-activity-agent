# 0040. A getting started guide with pictures

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

The pilot starts with real families. Most of them, and the older people whose phones run Elder Activity Sensor, won't read a long document. They need one short place that shows, with pictures, what to tap: on the website for the family, and on the phone for the person being looked after. The tester guide (`docs/guides/tester-guide.md`) is for testers and lives in the repository, where families never see it.

## Decision

- **A public page, `/guide`**, "Getting started": no sign-in needed, so it can be sent to anyone and opened from the phone app. Two parts, each a short list of numbered steps with a picture: *For the family* (sign in, connect the phone, Today, This week, Detailed readings, alert times and contacts) and *For Mum's phone* (`#phone`: install, setup code, agree, start recording, keep recording overnight, Send now, phone checks), then a few questions (location, a flat phone, stopping, not an emergency service, who to contact).
- **Pictures are illustrations**, drawn from the real wording of both apps, in `app/static/guide/`, and labelled as such. They are small (about 30 KB each), so the page loads quickly on a phone.
- **Linked from** the front page, Help, the invitation email (`server.public_url` + `/guide`) and the phone app's Settings, **How to use this app** (phone-sensor-logger `app.help_url`, which opens `#phone`).
- **Printable:** the browser's Print leaves out the menus, so a family can print it or save it as a PDF.

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| A public page with pictures (chosen) | One link for everyone; always current; the phone app can open it | Pictures need redrawing when screens change |
| A PDF only | Easy to attach | Goes out of date; awkward on a phone |
| Help inside each app | In context | Two copies to keep the same; nothing to send before installing |

## Consequences

- Families and testers get one link. Changing a screen in either app means checking its picture here too.
- The pictures are illustrations, so small differences from a real phone are expected and said on the page.

## Updates

- 2026-12-08: pictures redrawn in the Clear look (ADR 0042), from the real pages with sample data and the phone app's 0.8 screens; the guide says how to choose a look, that Detailed readings shows "phone used", and what counts as activity (ADR 0041). The PDF was made again.

## When to revisit

When either app's screens change noticeably, or families ask for a video instead.
