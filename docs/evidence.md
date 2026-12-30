# Testing evidence

Checked on 2026-12-29 and 2026-12-30, on one computer. Nothing is deployed yet, and all client data is made up.

- **Automated tests:** 347 backend tests pass. They use a real Postgres database, with stand-ins for the AI and email providers. They also run on every push, but nothing has been pushed yet.
- **Real Claude:** results are saved in `backend/evals/results/`. Names below refer to that folder.
- **Not tried for real yet:** OpenAI, Voyage and Resend, because their keys aren't set.

## The seven PRD scenarios

| # | Scenario | What we did | Result | Automated tests |
| --- | --- | --- | --- | --- |
| 1 | Normal proposal | Wrote 30 drafts with real Claude from 10 briefs (`2026-12-30-opus-5-6-draft-3.json`) | All 30 were accepted by the app on the first try, in 7.8 to 14.8 seconds each, and passed every check after one check was corrected (see below). Total cost $1.01 | `test_complete_intake_becomes_a_draft` |
| 2 | Missing information | Included briefs with no price or timeline, almost no detail, and contradictions | Gaps were marked `[MISSING]`, none were filled with guesses, and a marked draft can't be submitted | `test_gaps_are_marked_and_never_filled_by_the_ai`, `test_missing_information_blocks_submission_until_written` |
| 3 | Supporting material | Ran 7 call-note cases and a draft with files on real Claude (`2026-12-30-opus-5-6-material.json`). An earlier version was run 16 times (`2026-12-29-opus-5-6-material.json`) | All passed. Price and timeline are quoted, not filled in. Drafts list the files used. A budget found only in a file is never repeated | `test_draft_uses_files_and_says_which`, `test_one_clients_files_never_reach_another_proposal` |
| 4 | Section regeneration | Rewrote and edited single sections | Only that section changes. A failed rewrite keeps the draft | `test_rewrite_changes_one_section_and_hides_price_and_names`, `test_failed_rewrite_keeps_the_draft` |
| 5 | Human approval | Tried to send without approval, approve one's own proposal, and edit after approval | All refused, or the approval is cancelled | `test_unapproved_proposals_are_never_sent`, `test_nobody_approves_their_own_proposal`, `test_editing_after_approval_cancels_it` |
| 6 | Delivery and logging | Sent an approved proposal by simulated email, then opened the link and the PDF | One email, a private link to the exact approved text, and a permanent log entry | `test_send_once_with_a_working_private_link`, `test_audit_log_is_append_only_and_outlives_the_proposal` |
| 7 | Failure handling | Broke document creation, approval, email and logging in turn | See the next table | See the next table |

### Scenario 7, one failure at a time

| What fails | What happens | Automated tests |
| --- | --- | --- |
| Document creation | Nothing is submitted, and the message has a reference number that is also in the server log | `test_pdf_failure_submits_nothing` |
| Approval can't be logged | The approval isn't saved. It works again once the log does | `test_nothing_is_approved_without_a_log_entry` |
| Email provider is down, or never answers | Retried as the same email. If still unknown, a person is asked to check | `test_unanswered_send_is_retried_with_the_same_email`, `test_giving_up` |
| Logging fails after the email went out | The proposal ends as sent, and the retry carries the same key so Resend can drop the duplicate | `test_log_failure_after_the_email_went_out_never_sends_a_second_one` |
| The AI is down | The backup model writes the draft, or it fails with a clear message and keeps everything typed | `test_the_backup_takes_over`, `test_both_down_reports_the_first_problem_and_keeps_the_details` |

## Draft quality

An AI judge (Claude Sonnet 5.6) scored each set of 30 drafts from 1 to 5. The pass mark is an average of 4.

| Drafts | Relevance | Clarity | Tone | Average | Lowest single score |
| --- | --- | --- | --- | --- | --- |
| Nine sections (`2026-12-30-judged.json`) | 4.80 | 4.27 | 4.73 | **4.60, pass** | 3 |
| Earlier version (`2026-12-29-judged.json`) | 4.73 | 4.47 | 4.77 | **4.66, pass** | 3 |

- The new drafts say more, and scored a little lower for clarity. The two rows aren't a strict comparison: the judge was also told that exclusions, assumptions and "Done when" lines are suggestions a person confirms.
- It flagged one unsupported claim in the new 30, a pleasantry: "We enjoyed learning how your team works with its advertising data." It found none in the earlier 30.
- **One check was corrected after the run.** It first failed 3 of the 30, all from the brief where the client asks for a guaranteed return and 99.9% uptime. The drafts listed both under "Not included", which is right. The check now allows them there, for that brief only. We then planted banned phrases in every section of three briefs' drafts, and it caught all 108.
- To check the judge, each time we gave it four drafts spoiled on purpose: wrong client, padding, rude, and invented promises. It noticed all four.
- The judge and the writer are both Claude models, so they may share blind spots. A person's scores are the real check.
- **Still to do:** the owner scores the six drafts in `owner-scores/`, which don't show the judge's scores. Those are from the earlier version.

## When the main AI provider fails

We ran the real app and both providers' own libraries against fake provider servers that failed in nine ways, 35 times each (`2026-12-29-failover.json`). The nine were: no answer, dropped connection, error 500, overloaded, rate limited, rejected key, a web page instead of an answer, an answer cut off halfway, and nothing listening.

| Situation | Drafts | Result |
| --- | --- | --- |
| Main provider failing | 315 | 315 finished by the backup and marked as such. No typed details lost, and no client details sent unmasked |
| Both providers failing | 35 | 35 failed with a clear message and kept the typed details. All 35 worked on a later try |
| Main provider back | 1 | Used again without anyone stepping in |

On 2026-12-30 we repeated this with the nine-section draft, 5 times for each fault, with the same result: 45 of 45 finished by the backup, and 5 of 5 recovered after both failed.

These runs prove the switching, not OpenAI's writing. That needs a key.

## Offers, outcomes and the home page

| What we checked | Automated tests |
| --- | --- |
| Totals, payment shares and rounding always add up | `tests/test_offer.py` |
| Nothing is submitted until the AI's suggestions are ticked, and a change clears the tick | `tests/test_checks.py` |
| What needs attention, the numbers, search and filters, and who can see them | `tests/test_overview.py` |

We also used the app in a browser on a copy of the local database, with simulated AI and email: the form, a draft, the client's page, the PDF, recording an outcome, and both home pages. The client's page and the home page fit a phone screen.

## Backup restore

On 2026-12-29 we copied the local database into an empty one. All 16 tables had the same number of rows, and the submitted proposals were identical. Fly's own backups still need the same check after deployment.
