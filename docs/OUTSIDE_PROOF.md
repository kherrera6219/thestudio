# Outside Proof

Document number: TS-7.09
Document version: 1.0
Last updated: 2026-12-27
Status: Canonical
Audience: Owner and release owners

Tests on a build machine can't show everything. This page lists what still needs a real PC, real
money or another person, how to do it, and what came out. Nothing here counts as done until its
line in the record is filled in. What the machines do show is in the file
`release-evidence-<version>.json` of each release
([RELEASE_TRUST_PROMOTION_GATE.md](RELEASE_TRUST_PROMOTION_GATE.md)).

## 1. Install, update, restore and go back

Follow [WINDOWS_RELEASE_CHECKLIST.md](WINDOWS_RELEASE_CHECKLIST.md) on two PCs. On the second one,
also bring back a second copy of the backups
([how](DEPLOYMENT_DR_PLAYBOOK.md#on-a-new-pc-after-the-old-one-is-lost)).

## 2. New users

Three to five people who have never seen the studio each make a film alone. Use sample mode, so
that it costs nothing.

1. Say only: "Make a 15 second video about something you like, and watch the result."
2. Watch and stay silent. Write down where they stop, what they press by mistake and what they ask.
3. It passes when each finishes without help. Anything that stopped two people is fixed, then
   tried with someone new.

## 3. Keyboard and screen reader

A person who uses a screen reader every day is best. With NVDA and no mouse: write an idea, agree to
the cost, start the film, stop it, carry on, watch it, ask for a change, approve it, and find the
Health page. Note everything that was not announced, announced wrongly or could not be reached.
Then bring [ACCESSIBILITY_STATEMENT.md](ACCESSIBILITY_STATEMENT.md) up to date.

## 4. Legal review

A lawyer reads [PRIVACY_POLICY.md](PRIVACY_POLICY.md) and [TERMS_OF_SERVICE.md](TERMS_OF_SERVICE.md).
Both are drafts until then. Not needed while the owner is the only user.

## 5. A paid film

Start the *Paid smoke test* workflow by hand on the final version. It stops at $6. Create the GitHub
environment `paid-smoke` with yourself as reviewer first. Watch the film, and compare its price with
the bills of the providers.

## 6. Before other people use one studio

theStudio is made for one person on one PC. **Running it for several people is not supported**, also
not with `deploy/docker-compose.prod.yaml`: the console can't sign in with accounts there, and
everyone who gets in sees every film. It would first need:

- named accounts and sign-in in the console
- HTTPS from the browser to the console
- films that only their owner sees
- a security test by an outside company

## Record

| Date | Part | Version | By | Passed | What was found |
|---|---|---|---|---|---|
| | 1 to 6 | | | | Not done yet |
