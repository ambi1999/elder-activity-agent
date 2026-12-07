# 0042. Four looks, chosen in Settings; "clear" by default

- **Status:** Accepted
- **Date:** 2026-12-07

## Context

A tester rated the apps one star: "I cannot make out texts", "the navigation is hard to see", and it looked generic. On the website, labels, section headings, table text and the tab names were 11 to 13 px, many in mid-grey (#566170, 6:1), section headings were small grey capitals, the current tab was only a faint tint, and the font was whatever the phone had. The family app shows this website, so it had the same problems.

Three looks were drawn: clear and calm (A), big tiles (B) and navy (C). People differ, so the owner asked for a choice in Settings, keeping the original look too, without making the code complicated.

## Decision

- **Four looks, each a stylesheet over the original** (`app/looks.py`). No template or layout differs between looks, so a new page only needs checking, not building four times.
  - **Clear** (default): `look-clear.css`. Inter (served from this site, Latin subset, SIL Open Font License in `app/static/fonts/OFL.txt`), body text 17 px and nothing under 14 px, navy text, secondary text #3A4859 (9:1), bold section headings, teal buttons, a solid current tab, 2 px borders on status banners and inputs. Follows the phone's dark mode.
  - **Big text**: clear plus `look-big.css`. About 18% larger again, black outlines on cards, black buttons, a black tab bar with a yellow current tab. Always light. B's full tile layout was not built: it would need a second version of the screens.
  - **Navy**: clear plus `look-navy.css`. Light text on the brand navy, teal highlights. Always dark.
  - **Classic**: `app.css` alone, as before.
- **Chosen per person** in Settings, saved in `users.look` (migration 0014), so it follows them to every device. Empty means the site's default, `web.look` (`WEB__LOOK`), which also applies before signing in.
- **Contrast checked:** the brand check (`app/brand.py`) also checks white on the accent (buttons); tests check the smallest text and the secondary text's contrast.

The phone app has the same four looks (phone-sensor-logger ADR 0026).

## Alternatives considered

| Option | Pros | Cons |
|---|---|---|
| Looks as stylesheets over one layout (chosen) | Little code; every page gets every look | B's tile layout isn't possible |
| One new look only | Simplest | No choice for people who find it too large or too plain |
| Separate templates per look | Any layout | Every page built and tested several times |

## Consequences

- Every new page should be glanced at in each look; colours must use the variables, never fixed values.
- The guide's website pictures show the classic look; redraw them in the clear look when convenient.

## When to revisit

After pilot feedback; drop looks nobody uses.
