# Instructions for the browser agent: prepare the Google Cloud project for the calendar connection

You are working in the owner's Chrome, signed in with his Google account. He owns a small
web app, **QMT** (https://qmtraining.eu, a training studio's booking app). "Sign in with
Google" already works there. The app will soon write a member's booked trainings into a
calendar of its own in that member's Google Calendar. For that, the owner's Google Cloud
project needs three things set up. Do exactly these three tasks, in this order, and
nothing else. Then report back as described at the end.

## Rules for this job

- **Change only what a task names.** Do not edit, delete or create anything else.
- **Never click** any of these: "Submit for verification", "Prepare for verification",
  "Publish app", "Back to testing", "Delete", "Reset secret", "Create credentials",
  "Create client", "Enable billing", "Upgrade", or anything that asks for payment.
- **Never open, copy, show or repeat** a client secret or any key. You do not need one.
- **Do not type a password or a verification code.** If Google or Cloudflare asks for
  one, stop and tell the owner to enter it himself, then continue.
- **If a label or screen does not match** what is written here, look for the nearest
  equivalent. If you are not sure it is the same thing, stop and ask the owner instead of
  guessing.
- Before each change that you save, tell the owner in one sentence what you are about to
  save.

## Which project

Open https://console.cloud.google.com. The right project is the one whose OAuth client
has the redirect address `https://qmtraining.eu/prijava/google/povratak`. It was probably
named "QMT".

To check: menu (☰) > **Google Auth platform** > **Clients**, open the web client and look
at "Authorized redirect URIs". Look only; change nothing on that page. If no project has
that address, stop and ask the owner.

## Task 1: enable the Google Calendar API

1. With the right project selected: menu (☰) > **APIs & Services** > **Library**.
2. Open **Google Workspace**, or search for "Google Calendar API".
3. Open **Google Calendar API** and click **Enable**.

Done when the page shows the API as enabled (a "Manage" button, or "API Enabled"). If it
was already enabled, say so and go on.

## Task 2: add one calendar permission (scope)

1. Menu (☰) > **Google Auth platform** > **Data Access**.
2. Click **Add or Remove Scopes**.
3. Find the section **Manually add scopes** and paste exactly this into its box, then add
   it to the table:

   ```
   https://www.googleapis.com/auth/calendar.app.created
   ```

   If the scope is already listed in the table (it may be, now that the API is enabled),
   tick it there instead.
4. Make sure that scope is ticked. Do not tick or untick any other scope.
5. Click **Update**, then **Save** on the Data Access page.

Done when the Data Access page lists
`https://www.googleapis.com/auth/calendar.app.created`.

Then note, without changing anything:

- Under which heading the scope is listed: **non-sensitive**, **sensitive** or
  **restricted**.
- Any message the console now shows about verification (copy its wording).
- On **Google Auth platform** > **Audience**: the publishing status ("In production" or
  "Testing"), the user type, and any user cap shown.
- On **Google Auth platform** > **Verification Center** (if it exists): the status lines
  as shown.

## Task 3: prove that qmtraining.eu belongs to the owner (Search Console)

Use the same Google account as for the Cloud project.

1. Open https://search.google.com/search-console.
2. Click **Add property** (it may be in the property selector at the top left).
3. Choose **Domain**, enter `qmtraining.eu`, and continue.
4. Search Console shows a TXT record that starts with `google-site-verification=`. Copy
   the whole value.
5. In a new tab open https://dash.cloudflare.com, open the site **qmtraining.eu**, then
   **DNS** > **Records**.
6. Click **Add record** and fill in:
   - Type: **TXT**
   - Name: `@`
   - Content: the value copied in step 4
   - TTL: Auto

   Save. Do not change or delete any other record. If a `google-site-verification` TXT
   record already exists, leave it and add this one beside it.
7. Back in Search Console click **Verify**. If it says the record was not found, wait two
   minutes and click **Verify** again; try up to five times.

Done when Search Console says ownership is verified. If qmtraining.eu was already a
verified property, say so and add no record.

## Report back to the owner

Write a short report with exactly these points, so he can paste it to his developer:

1. **Project:** its name and ID.
2. **Calendar API:** enabled now / was already enabled / could not (and why).
3. **Scope:** added / was already there / could not (and why); the heading it is listed
   under (non-sensitive, sensitive or restricted); the wording of any verification
   message; the publishing status, user type and user cap from Audience; the Verification
   Center's status lines.
4. **Search Console:** verified / already verified / not yet (and the last message shown);
   whether a TXT record was added in Cloudflare.
5. **Anything you were unsure about or did not do.**

Do not include the client secret, any key, or the content of other DNS records in the
report.
