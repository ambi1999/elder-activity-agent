# 0044. A family may start without a person; an optional phone number to call

- **Status:** Accepted
- **Date:** 2026-12-13

## Context

The admin's Create a family form required the person looked after. A care team (a home care provider's nurses) or a family that hasn't decided yet then had to invent a name, and the owner can add people anyway under Settings, Add a person.

An alert tells a family member or a nurse that someone needs checking, but not how to reach them. A family knows Mum's number; a nurse looking after 20 clients has to look it up. Earlier the service deliberately stored no phone number.

## Decision

- **The person is optional when the admin creates a family.** The time zone is needed only with a name. Without a person, the invitation asks the owner to add the people they look after, and an owner whose families have nobody yet sees "Add the first person you look after" with an Add a person button.
- **A Details page per person**, where an owner changes the name and time zone (there was no way to before) and an optional **phone to call**. Other members see the details and can call, but not change them. Add a person takes the number too.
- **The number:** 8 to 15 digits, with spaces, brackets, dashes and an optional leading +, so Australian and international numbers fit. It's stored as typed, with spaces tidied (`people.phone`, migration 0017), and dialled as digits.
- **Where it shows:** a Call button on the person's page and on every alert page, for every member, because carers are often viewers; and a last line in alert emails and Telegram messages, "To call Mum: 0412 345 678". **Never in phone notifications** (ADR 0043), which show on lock screens. Never on the admin pages.

## Alternatives considered

| Option | Why not |
|---|---|
| Keep the person required | Care teams and families without a name ready invent one |
| Remove the person from the admin form | Every family gets one more step |
| Number only on the website | A nurse reading the alert email would still have to sign in to find it |
| Number in phone notifications too | Visible to anyone who glances at the lock screen |
| Australian numbers only | Families have relatives and carers abroad |

## Consequences

- A new kind of personal data: the privacy policy says so ("if the family adds one, a phone number to call them"). It's deleted with the person or the household.
- A Call button on a computer may open a calling app or do nothing, so the number is always shown as text too.
- Owners can now rename a person and fix a wrong time zone.
