# AI proposal application: one-page overview

**What it does.** A salesperson enters a client's details, or gives the app call notes and files. Claude writes a proposal. The salesperson edits it, an approver checks it, and the client gets a private link to exactly the approved text.

**Status.** Runs locally, for made-up client data only. Test results are in [evidence.md](evidence.md), and the reasons behind each choice are in [decisions.md](decisions.md).

## How a proposal moves

1. **Details.** Typed into a form, read from call notes, or sent in by a call notetaker. A person checks anything the AI read.
2. **Draft.** The AI writes the words. Our code lays out the prices, payments and milestones a person entered, works out the total, and marks gaps `[MISSING]`.
3. **Review.** The salesperson edits or rewrites one section at a time, and ticks that they checked what the AI suggested. A draft with gaps or unticked parts can't be submitted.
4. **Approval.** Submitting locks the text. Someone other than the author approves it or asks for changes.
5. **Delivery.** The salesperson presses Send. The client gets a link that expires after 30 days, with a PDF download. The offer has its own end date, up to 30 days.
6. **Outcome.** The salesperson records won, lost or no decision. The home page shows what needs attention, and a few numbers.

## Parts

| Part | Job |
| --- | --- |
| Web app (Next.js) | Screens. The browser talks only to this |
| API (FastAPI) | Rules, permissions and data |
| Worker | Slow jobs: AI, reading files, email. It retries, and recovers if it is restarted |
| Postgres | Data, job queue, file search and the permanent log |
| Claude, with OpenAI as backup | Writing, and reading call notes |
| Voyage | Finding the relevant parts of long files |
| Resend | Email, and news of deliveries and bounces |

## Who can do what

| Role | Can |
| --- | --- |
| Salesperson | Write, submit and send their own proposals |
| Approver | Approve any submitted proposal except their own |
| Manager | Read every submitted proposal, move proposals between salespeople, turn off client links, and confirm new approvers and managers. Can't open drafts |
| Admin | Add, suspend and turn off accounts, and manage AI models and the company library. Admins can't see proposals |

One person can have several roles.

## Safeguards

- **Client details:** names, emails and phone numbers are swapped for placeholders before anything goes to an AI provider. A shortened company name can get through.
- **Approval:** checked on the server and tied to a fingerprint of the exact text. Editing afterwards cancels it.
- **Log:** approvals and sends are saved together with their log entry, or not at all. The log can't be edited.
- **Spending:** AI calls stop at $5 a day or $15 in total.
- **Email:** only addresses on a server-side list can receive one.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| A message with a reference number | Search the server logs for that number |
| "Generation failed" | Press generate again. Nothing typed is lost |
| "Delivery uncertain" | Check with the client or in Resend, then tell the app what happened |
| Someone leaves, or an account may be misused | An Admin suspends it at once. A Manager then moves the open proposals, and the account can be turned off |
| AI is off | See Admin, AI settings, for spending and each provider's state |

## Not included

Single sign-on, several companies on one system, malware scanning, reading scanned documents, Word export and e-signatures. See [go-live.md](go-live.md) for what must happen before real client data is used.
