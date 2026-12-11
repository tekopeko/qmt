# Cloudflare's human check (Turnstile) on sign-up: in the plan, not built

11.12.2026. The owner, after a program's account on production (10.12.2026) and the
guards that answered it: "lets keep the turnstile in the plan". Nothing of it is in the
code.

## Why it waits

The sign-up has four simple guards since 11.12.2026 (`docs/shell.md`): a name holds no
link, the forms' hidden field, the throttles (20 sign-ups an address in 15 minutes, 500
auth emails a day), and an account nobody confirmed deleted after 7 days. An account
that is not confirmed can do nothing and no longer stays. Turnstile is the next step up:
stronger, but it loads a third party's script on the sign-up forms and needs keys.

## When to build it

On the owner's word, or when the log shows programs getting past the simple guards:

- `[signup] N account(s) not confirmed in 7 days deleted` appearing week after week
  with more than a few ids;
- `[mail] auth emails capped` (the day's cap reached by sign-ups);
- an advert arriving in a member's inbox through the app's own emails.

## What the owner does first

1. In his Cloudflare account (the zone of qmtraining.eu is his): Turnstile → add a
   widget for `qmtraining.eu`, mode "Managed".
2. Puts the two keys into `../webhost/env/qmt.env` himself, never in chat:
   `TURNSTILE_SITE_KEY` (public, goes into the page) and `TURNSTILE_SECRET_KEY`.

## What gets built

- `config.turnstile()`: on only with both keys; off, nothing below exists on any page
  (the pattern of `config.google_calendar()`). `tests/conftest.py` blanks both.
- The widget on both sign-up forms (`signup.html` and the login window's form in
  `base.html`) and on Google's completion page if programs use that way; Cloudflare's
  script loaded on those forms alone, never on a member's page. No script: the form
  says the check needs it.
- `POST /signup`: the form's token checked with Cloudflare's verify call before
  anything is hashed or looked up; one small file that talks to Cloudflare, as
  `google.py` is the only one that talks to Google, with a short timeout.
- **Cloudflare down or slow**: decide with the owner before building. My proposal: let
  the sign-up through (the four guards still stand) and log it, so an outage there
  never closes the studio's sign-up.
- A refused check: a Croatian sentence on the sign-up page, as every refusal.
- The service worker's `VERSION` if a cached asset changes; the design audit at 390 and
  360 px in both themes (the widget has its own light and dark look).
- Tests: Cloudflare publishes test keys that always pass, always fail and force a
  challenge; the suite calls no real host (`conftest.py`'s rule), so the verify call is
  stubbed there.

Check Cloudflare's current documentation before writing any of it: the script's
address, the form field's name, the verify call and the test keys are from memory here.

## Privacy

The privacy notice already names Cloudflare for protecting and delivering the traffic
(`copy.PRAVNO_PRIVATNOST`). Turnstile sets no advertising cookie, but it does read the
visitor's browser to tell a person from a program: add one line to the notice in the
same change, and ask the lawyer to read it if the notice is with them then.

## Not chosen

- **A too-fast check** (a form sent within seconds of the page): offered on 10.12.2026
  and left out, a person with autofill could be refused without knowing why.
- **A list of throwaway email providers**, a letters-only rule for names: both refuse
  real people (two members' names that day would have failed the second).
