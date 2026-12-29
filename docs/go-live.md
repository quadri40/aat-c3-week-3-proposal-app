# Go-live checklist

This build is for fictional client data only. Everything here must be done before real client data goes in.

## Before the demo deployment

- [ ] Turn on the `vector` extension for the app's database, on the cluster's Extensions page in the Fly dashboard. Fly's docs [list it as supported](https://docs.fly.io/mpg/extensions) and it is set per database. They don't say whether the app's database user may turn it on itself, so do this before the first migration.
- [ ] Choose Postgres 17, the version we test on. Fly can't upgrade a cluster's major version later.
- [ ] Set every key as a Fly secret, never in a file.
- [ ] Try OpenAI, Voyage and Resend with real keys. Until now only stand-ins have answered. For OpenAI, check that drafts aren't cut short: its hidden reasoning counts towards our 8,000-token limit.

## Before real client data

- [ ] Opt out of Voyage using our data for training. It needs a payment method on file and an organization Admin: Voyage dashboard, Organization, Terms of Service.
- [ ] Agree data processing terms with each provider that gets client data: Anthropic, OpenAI, Voyage, Resend and Fly.
- [ ] Accept, or remove, the 30-day retention that Claude Opus 5.6 requires.
- [ ] Let people change their own password. Today an Admin sets it, and so has seen it.
- [ ] Set retention periods for proposals, uploaded text and access logs.
- [ ] Add automatic detection of names in free text. Today only the names typed in the form are hidden, so a shortened company name gets through.
- [ ] Remove the demo accounts and the "made-up client details only" notice.
- [ ] Restore a backup of the live database into a spare one, and check it.
