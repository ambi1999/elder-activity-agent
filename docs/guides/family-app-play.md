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

1. For a new version (not the first): bump `versionCode` by 1 and `versionName` in `android/app/build.gradle.kts`, in a pull request.
2. After merging, tag `main`:

   ```bat
   git switch main
   git pull
   git tag family-v1.0.0
   git push origin family-v1.0.0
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

4. **Store listing**: the icon (512 × 512) and feature graphic (1024 × 500) from the pull request, at least two phone screenshots of the website (sign-in, a person's day), and:
   - Short description: "For families: see that an older relative's day is going as usual."
   - Full description, first lines: "For family members. Installing on the phone of the person you look after? Get Elder Activity Sensor instead. Elder Activity lets families see that an older person's day is going as usual, from the steps, movement and battery of their phone, and alerts you if something looks unusual. Their phone needs the Elder Activity Sensor app, connected with a setup code from this app. Sign in with the code we email you. Elder Activity is not a medical device or an emergency service: in an emergency, call 000."
   - Category: Health & Fitness. Contact email: the support address.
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
