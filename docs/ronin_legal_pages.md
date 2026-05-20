# Ronin Data Solutions — Pages to Spin Up for Meta App Live Mode

Drop these on `ronindatasolutions.com`. Three pages + one icon. Once live,
fill the URLs into the Meta App Basic Settings, flip the App Mode toggle to
Live, and the Marketing API will start accepting ad creates.

## URL → Meta field mapping

| Meta Basic Settings field | URL to enter |
|---|---|
| Privacy Policy URL | `https://ronindatasolutions.com/privacy` |
| Terms of Service URL | `https://ronindatasolutions.com/terms` |
| User data deletion → Data deletion instructions URL | `https://ronindatasolutions.com/data-deletion` |
| App domains | `ronindatasolutions.com` (no `https://`) |
| App icon | 1024×1024 PNG (uploaded inline, no URL) |

---

# Page 1 — `/privacy`

```markdown
# Privacy Policy

**Last updated:** [DATE]

Ronin Data Solutions ("we", "our", "us") provides marketing analytics and
ad-sync tooling. This policy explains what we collect, how we use it, and
your rights.

## 1. What we collect

When you connect your accounts to our platform, we collect:

- **Contact information you provide** — name, business email, phone number.
- **Ad performance data** — campaign, ad set, and ad-level metrics from
  connected Meta ad accounts.
- **CRM contact data** — contacts, lifetime value, and tags from connected
  GoHighLevel (GHL) accounts.
- **Transaction metadata** — Stripe payment IDs, amounts, and timestamps
  from connected Stripe accounts. We do **not** store credit-card numbers.

## 2. How we use it

- Sync customer LTV signals between GHL and Meta to improve ad-targeting
  accuracy.
- Send Stripe purchase events to Meta's Conversions API for attribution.
- Generate audit reports and dashboards about your ad campaigns.

## 3. How we share it

We do not sell your data. Data is shared only with the third-party
platforms you have explicitly authorized us to connect with (Meta,
GoHighLevel, Stripe). We may share aggregated, anonymized statistics
publicly, but never anything identifying you or your customers.

## 4. Data retention

We retain your account data while your account is active, plus up to 90
days after cancellation for backup-recovery purposes. After that, all
identifying data is deleted.

## 5. Your rights

You have the right to access, correct, or delete the personal data we
hold about you. To exercise any of these rights, email
**contact@ronindatasolutions.com**. We will respond within 30 days.

You can also request deletion at any time via our
[data deletion page](https://ronindatasolutions.com/data-deletion).

## 6. Cookies & tracking

Our application uses cookies only for session authentication. We do not
use third-party advertising cookies or trackers on our own site.

## 7. Children

Our platform is for business use only. We do not knowingly collect data
about children under 13.

## 8. Changes to this policy

We may update this policy from time to time. Material changes will be
announced at least 30 days in advance via email to account owners.

## 9. Contact

Ronin Data Solutions
**Email:** contact@ronindatasolutions.com
```

---

# Page 2 — `/terms`

```markdown
# Terms of Service

**Last updated:** [DATE]

By using Ronin Data Solutions ("the Service"), you agree to these terms.

## 1. What the Service does

Ronin Data Solutions provides a marketing-data sync and analytics platform
that connects Meta Ads, GoHighLevel, and Stripe to surface insights and
optimize ad campaigns.

## 2. Your account

- You must be authorized to connect any account (Meta, GHL, Stripe) you
  link to the Service.
- You are responsible for keeping your credentials secure.
- You agree not to use the Service to violate any third-party platform's
  terms (Meta Platform Terms, Stripe Services Agreement, etc.).

## 3. Acceptable use

You agree not to:

- Reverse-engineer, decompile, or attempt to extract source code.
- Use the Service to send unsolicited communications.
- Upload data you do not have the right to process.
- Resell the Service or sublicense access without written permission.

## 4. Data ownership

You retain ownership of all data you upload or connect. We hold a limited
licence to process that data only to deliver the Service.

## 5. Limitations of liability

The Service is provided "as is". To the maximum extent permitted by law,
Ronin Data Solutions is not liable for indirect, incidental, or
consequential damages arising from your use of the Service.

## 6. Termination

You may cancel your account at any time. We may suspend or terminate
accounts that violate these terms.

## 7. Governing law

These terms are governed by the laws of the State of Texas, USA. Disputes
will be resolved in the state or federal courts of Travis County, Texas.

## 8. Contact

**Email:** contact@ronindatasolutions.com
```

---

# Page 3 — `/data-deletion`

```markdown
# Data Deletion Request

We respect your right to delete the personal data we hold about you.

## How to request deletion

Send an email to **contact@ronindatasolutions.com** with:

- Subject line: `Data Deletion Request`
- The email address(es) and/or business name associated with your account
- Optional: a short note describing which data you want deleted (full
  account, specific connected accounts, etc.)

## What happens next

1. We confirm receipt within **2 business days**.
2. We verify your identity to prevent unauthorized deletion requests.
3. We delete your data from production systems within **14 days** and
   from backup systems within **90 days**.
4. We send you a confirmation email when the deletion is complete.

## What we delete

- All contact information you provided
- All synced data from your connected Meta, GoHighLevel, and Stripe
  accounts
- All audit reports and dashboard snapshots tied to your account

## What we may retain

- Aggregated, anonymized usage statistics
- Records we are legally required to keep (e.g. tax records, fraud-
  investigation logs) for the period required by law

## Contact

**Email:** contact@ronindatasolutions.com
**Response time:** within 2 business days
```

---

# App icon

- **Size:** exactly 1024×1024 pixels
- **Format:** PNG (transparent background preferred, solid is fine)
- **Content:** Ronin Data Solutions logo, centered
- **Where to upload:** Meta App Dashboard → Settings → Basic → App Icon
  field

---

# After the pages are live — flip to Live mode

1. Confirm each URL loads in an incognito browser tab (Meta's crawler
   needs them publicly reachable, no auth wall).
2. Meta App Dashboard → Settings → Basic
   - Privacy Policy URL → `https://ronindatasolutions.com/privacy`
   - Terms of Service URL → `https://ronindatasolutions.com/terms`
   - User data deletion → `https://ronindatasolutions.com/data-deletion`
   - App domains → `ronindatasolutions.com`
   - Upload the 1024×1024 icon
3. **Save Changes** at bottom.
4. Top of dashboard → **App Mode** toggle → switch from Development to
   **Live**.
5. Done. Re-run the Phase 7 ad-creation command; Meta will accept it.

---

# Disclaimer

These templates are starting points, not legal advice. Have an attorney
review before publishing if you're processing data for clients in
regulated industries or EU jurisdictions.
