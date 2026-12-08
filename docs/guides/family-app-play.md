# The family app on Google Play

How the family app **Elder Activity** (`au.com.techdatainnovate.elderactivity`) gets from `android/` to families' phones (ADR 0037). It is the website in a Trusted Web Activity: Chrome shows `https://elderactivity.techdatainnovate.com.au/` full screen. Changes to the website need **no** new app release; only changes in `android/` (name, icon, links, library updates) do.

The phone app on the older person's phone, **Elder Activity Sensor**, is released separately from phone-sensor-logger (its `docs/play-store.md`). The two apps have **different upload keys**.

## 1. Create the family app's upload key (once)

In Command Prompt. Keep the file outside the repository and back it up (USB drive and password manager):

```bat
"C:\Program Files\Android\Android Studio\jbr\bin\keytool.exe" -genkeypair -v -keystore C:\Ambi\workspace\01devops\01KeysForLoggerApp\family-upload.jks -alias family-upload -keyalg RSA -keysize 4096 -validity 10000
```

Use a new password (save it in your password manager) and the business name as the organisation. Then turn the file into text for GitHub:

```bat
powershell -NoProfile -Command "[Convert]::ToBase64String([IO.File]::ReadAllBytes('C:\Ambi\workspace\01devops\01KeysForLoggerApp\family-upload.jks')) | Set-Content -NoNewline C:\Ambi\workspace\01devops\01KeysForLoggerApp\family-upload.b64"
```

## 2. Add the GitHub secrets (once)

In **elder-activity-agent** on GitHub: **Settings → Secrets and variables → Actions → New repository secret**:

| Name | Value |
|---|---|
| `FAMILY_UPLOAD_KEYSTORE_BASE64` | the whole contents of `family-upload.b64` (open in Notepad, copy all) |
| `FAMILY_SIGNING_STORE_PASSWORD` | the keystore password |
| `FAMILY_SIGNING_KEY_ALIAS` | `family-upload` |
| `FAMILY_SIGNING_KEY_PASSWORD` | the keystore password again |

Then delete `family-upload.b64`. Never paste the passwords or the file into chat, issues or screenshots.

## 3. Build a release bundle

1. For a new version (not the first): bump `versionCode` by 1 and `versionName` in `android/app/build.gradle.kts`, in a pull request. A new version is only needed when the app itself changes (its name, icon, permissions, links, libraries); changes to the website reach the app as soon as they're deployed. 1.1.0 was one: it added the permission to show notifications.
2. After merging, tag `main`:

   ```bat
   git switch main
   git pull
   git tag family-v1.1.0
   git push origin family-v1.1.0
   ```

3. **Actions → family-app**: open the tag's run and download **family-app-release-aab** (a ZIP holding `app-release.aab`).

## 4. Create the app in Play Console (once)

1. **Create app**: name **Elder Activity**, package name `au.com.techdatainnovate.elderactivity` (it must match `applicationId` in `android/app/build.gradle.kts` and can never be changed), default language English (Australia), app, free, accept the declarations.
2. **Test and release → App integrity**: Play App Signing (the default).
3. **App content** (read each question in the current form; Google changes the wording):

   | Section | Answer |
   |---|---|
   | Privacy policy | `https://elderactivity.techdatainnovate.com.au/privacy` |
   | App access | "All or some functionality is restricted". Make a review sign-in (below) and give the email address as the username, the 6-digit code as the password, and the instructions shown with it |
   | Ads | No ads |
   | Content rating | Questionnaire: a utility; users can't talk to strangers (only invited family members see a household) |
   | Target audience | 18 and over |
   | Health apps | Activity information for families; not a medical device and not an emergency service |
   | Data safety | See below |
   | Financial features, government app | None / No |

4. **Store listing** (Grow → Store presence → Main store listing). Category: Health & Fitness; contact email: the support address; website: `https://elderactivity.techdatainnovate.com.au`.
   - **App name:** Elder Activity
   - **Short description** (80 characters at most): See that Mum or Dad's day is going as usual, and know if something looks wrong.
   - **Full description:**

     > For family members. Installing on the phone of the person you look after? Get Elder Activity Sensor instead.
     >
     > Elder Activity shows you, at a glance, that Mum or Dad's day is going as usual, from the phone they already carry. No cameras, no wearables, and it never records where they are.
     >
     > • Today: whether all is OK, when they were last active, their steps and active hours.
     > • This week: steps, when they got up and went to bed, and how often they woke in the night.
     > • Alerts: if there's no activity for longer than usual while they're normally awake, or their phone stops sending, you're told straight away by a notification on your phone (urgent, normal or quiet: you choose), and by email.
     > • "I'm checking": tap the alert and tell the rest of the family you're on it, so not everyone rushes at once.
     > • Why? Every status shows exactly what counted. Using the phone counts (unlocking or picking it up); a message lighting up the screen doesn't.
     > • The whole family can share the looking-after.
     > • Easy to read: choose your look in Settings: Clear, Big text, Navy or Classic.
     >
     > Their phone runs the free Elder Activity Sensor app, set up with a code you send them. By invitation: you'll get an email to sign in.
     >
     > How it works, with pictures: https://elderactivity.techdatainnovate.com.au/guide
     >
     > Elder Activity is a wellness aid, not a medical device or an emergency service. In an emergency, call 000.

   - **App icon** (512 × 512): [`docs/store/family-icon-512.png`](../store/family-icon-512.png), the same as the launcher icon.
   - **Feature graphic** (1024 × 500): [`docs/store/family-feature-1024x500.png`](../store/family-feature-1024x500.png).
   - **Phone screenshots** (2 to 8), in the Clear look: the overview, Mum's Today, This week and Detailed readings. Use the demo family (Admin → Create or refresh the demo family): no real person's data.
   - **Release notes** for the first release: "First release. See that Mum or Dad's day is going as usual, with alerts by email or Telegram if something looks unusual. By invitation: you'll get an email to sign in."
   - **Release notes** for 1.1.0 (version code 2), which adds notifications (ADR 0043):

     ```text
     Alerts on your phone:
     • Get a notification as soon as there's an alert. Turn it on in Settings, then Alerts on this phone.
     • Choose Urgent (sound, stays on screen until tapped), Normal or Quiet, and send yourself a test.
     • Tap an alert, then press "I'm checking" so the rest of the family knows.
     ```
5. **Countries**: Australia only, for each track.

### A review sign-in for Google

Google's reviewers can't receive our sign-in email, so give them a one-time code:

1. In the admin pages, **Create a family** for testing only (for example household "Play review", person "Mum", owner "Reviewer" with an address of yours such as `playreview@techdatainnovate.com.au`). Optionally connect a test phone so it shows data.
2. Open that household → **Sign-in for Google's app review** → choose the member, add a note ("family app 1.0.0 review") → **Make a review sign-in**.
3. Copy the email address, the code and the instructions into **App content → App access** straight away. The code is shown once, works once and lasts `admin.review_signin_days` (30) days. Make a new one for each version sent for review.

### Data safety

The app shows the website, so the website's data counts. Data is collected by our service (not shared), encrypted in transit, and users can ask for it to be deleted.

| Data type (Play's names) | Collected | Why | Optional |
|---|---|---|---|
| Personal info → Name | Yes | Account management, App functionality | No |
| Personal info → Email address | Yes | Account management, App functionality | No |
| Personal info → Other info | Yes: a Telegram chat, if a family member connects one for alerts | App functionality | Yes |
| Device or other IDs | Yes: the address the phone's browser gives for notifications, if a family member turns on alerts on their phone (ADR 0043) | App functionality | Yes |
| Health and fitness → Fitness info | Yes: the older person's activity, shown to their family | App functionality | No |
| App activity → Other actions | Yes: alerts acknowledged, settings changed | App functionality | No |

## 5. Internal test, then closed test

1. **Testing → Internal testing → Testers**: your Google account. **Create release** → upload `app-release.aab` → release notes → **Start rollout**.
2. Install from the opt-in link and check: the app opens the website, sign-in with a code works, a sign-in link from an email opens the app (once step 6 is done), and Back leaves the app.
3. For the pilot families: **Closed testing** with their Google accounts, **Add from library** the same bundle, and send them the opt-in link, as for the phone app.

### Send the older person's phone to the right app

The sign-in page (in the app and on the website) asks "Is this the phone of the person being looked after?" and links to Elder Activity Sensor, as do setup links opened in a browser. The link is the phone app's Google Play page, which works once that app is public. During the closed test, set it to the phone app's opt-in link: Render → **elder-activity-agent → Environment** → `PAIRING__INSTALL_URL` = the opt-in link from the phone app's **Closed testing → Testers** tab. Remove it when the phone app goes public.

## 6. After the first upload: full screen, and sign-in links open the app

1. Play Console → **Test and release → App integrity → App signing** → copy the **SHA-256 certificate fingerprint** of the **app signing key**.
2. Render → **elder-activity-agent → Environment**: add `FAMILY_APP__ANDROID_CERT_SHA256` with that value, and save (the service restarts).
3. Check `https://elderactivity.techdatainnovate.com.au/.well-known/assetlinks.json` lists `au.com.techdatainnovate.elderactivity`. Reinstall or update the app on the phone: the address bar is gone.

## Checklist for each release of the app

- [ ] `versionCode` bumped and `versionName` updated (not needed for website changes)
- [ ] **family-app** run green on `main`, tag pushed, the tag's run green
- [ ] Installed from the internal test: opens full screen, sign-in by code works, a sign-in link opens the app
