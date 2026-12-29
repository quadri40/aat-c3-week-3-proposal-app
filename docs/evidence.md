# Testing evidence

Checked on 2026-12-29, on one computer. Nothing is deployed yet, and all client data is made up.

- **Automated tests:** 274 backend tests pass. They use a real Postgres database, with stand-ins for the AI and email providers. They also run on every push, but nothing has been pushed yet.
- **Real Claude:** results are saved in `backend/evals/results/`. Names below refer to that folder.
- **Not tried for real yet:** OpenAI, Voyage and Resend, because their keys aren't set.

## The seven PRD scenarios

| # | Scenario | What we did | Result | Automated tests |
| --- | --- | --- | --- | --- |
| 1 | Normal proposal | Wrote 30 drafts with real Claude from 10 briefs (`2026-12-29-opus-5-6-draft-2.json`) | All 30 passed every check on the first try, in 6.5 to 10.3 seconds each. Total cost $0.66 | `test_complete_intake_becomes_a_draft` |
| 2 | Missing information | Included briefs with no price or timeline, almost no detail, and contradictions | Gaps were marked `[MISSING]`, none were filled with guesses, and a marked draft can't be submitted | `test_gaps_are_marked_and_never_filled_by_the_ai`, `test_missing_information_blocks_submission_until_written` |
| 3 | Supporting material | Ran 14 call-note cases and 2 drafts with files on real Claude (`2026-12-29-opus-5-6-material.json`) | All 16 passed. Drafts list the files used. A budget found only in a file is never repeated | `test_draft_uses_files_and_says_which`, `test_one_clients_files_never_reach_another_proposal` |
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

An AI judge (Claude Sonnet 5.6) scored the 30 drafts from 1 to 5 (`2026-12-29-judged.json`). The pass mark is an average of 4.

| Relevance | Clarity | Tone | Average | Lowest single score |
| --- | --- | --- | --- | --- |
| 4.73 | 4.47 | 4.77 | **4.66, pass** | 3 |

- It found no unsupported claims in any of the 30.
- To check the judge, we gave it four drafts spoiled on purpose: wrong client, padding, rude, and invented promises. It noticed all four.
- The judge and the writer are both Claude models, so they may share blind spots. A person's scores are the real check.
- **Still to do:** the owner scores the six drafts in `owner-scores/`, which don't show the judge's scores.

## When the main AI provider fails

We ran the real app and both providers' own libraries against fake provider servers that failed in nine ways, 35 times each (`2026-12-29-failover.json`). The nine were: no answer, dropped connection, error 500, overloaded, rate limited, rejected key, a web page instead of an answer, an answer cut off halfway, and nothing listening.

| Situation | Drafts | Result |
| --- | --- | --- |
| Main provider failing | 315 | 315 finished by the backup and marked as such. No typed details lost, and no client details sent unmasked |
| Both providers failing | 35 | 35 failed with a clear message and kept the typed details. All 35 worked on a later try |
| Main provider back | 1 | Used again without anyone stepping in |

These runs prove the switching, not OpenAI's writing. That needs a key.

## Backup restore

On 2026-12-29 we copied the local database into an empty one. All 16 tables had the same number of rows, and the submitted proposals were identical. Fly's own backups still need the same check after deployment.
