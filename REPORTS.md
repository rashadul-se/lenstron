# Reporter and Decision tabs

A report is developed like a codebase, then goes to the editors, who decide whether it becomes an article.

```
Reporter tab                               Decision tab (editors)                          Reporter tab
Develop -> commit/branch/merge/tag -> push -> Submit  ->  verify sources, legal, label, theory, risk  ->  Publish -> Reviewed archive + impression score
                                                      \-> Request changes (back to the reporter)
                                                      \-> Reject (archived, impression capped at 40)
```

## Reporter tab (`/staff/reports`)

| Part | What it holds |
|---|---|
| **A. Develop** | title, sponsored amount estimate and sponsor, key image, key text, key wave (MP3, WAV or MP4), the report text (formatting marks below) |
| **B. Chartered accountability** | cards: evidence (category, link, summary), sources (text books, field, corporate, industry), up to three findings, a summary |
| **C. Defending the report** | three passes (summary/sources/strength, competitors/contrast, impact + mass-media, crisis, criminology and penology theory), then the conclusion: propositions, argument types, truth and validity type, statements or full report, evidence, support files; requests for payout, a community poll and a focused group |
| **History (git)** | commit, branch (and switch), checkout, merge, resolve, revert, tag, push, discard, diff, log |
| **Investigate** | type a claim or topic (and optionally one https page): checkable claims, verification questions, evidence to look for, legal flags, wording, related stories; add any claim as an evidence card |
| **Preview** | the formatted report and a risk preview |

Formatting marks in the text box: `# Heading`, `## Subheading`, `**bold**`, `*italic*`, `- bullet`, `1. numbered`, `> quote`, `---`, `[text](https://link)`. Raw HTML is never run.

### Git rules (enforced in the core tier)

* A commit is identified by a SHA-256 of its content, parents, author, time and message. Commits are never changed or deleted. The Decision tab recomputes every hash and refuses to publish if one fails.
* You cannot switch branch or merge with uncommitted changes (commit or discard first). Merging is a field-level three-way merge; a field changed differently on both sides is a conflict you resolve (ours, theirs, or keep your edit). A resolved merge is a commit with two parents.
* Push is fast-forward only; there are no force pushes. Tags are permanent. Revert adds a new commit that restores old content.
* Only the owner can change a report, and only while it is a draft or has changes requested. After **Submit** it is frozen until the editors decide. Submit needs a clean working copy, pushes the branch, and sends exactly the committed version.

## Decision tab (`/staff/decision`, editors and admins)

1. **Sources**: a verdict per evidence card (verified, partly, unverified, disputed) and source-validity requests by email, text, caller list or letter/guest list. Email, text and call buttons open your own mail, messages and phone with a ready message; the system does not send anything itself. Record each answer.
2. **Legal affairs**: defamation, privacy, contempt/sub judice, copyright, minors, disclosure: OK, issue or not applicable.
3. **Label and theory**: the article label, and a check that the reporter's theories fit. A sponsored report is always labelled "Sponsored report" and names the sponsor; the amount stays internal.
4. **Media and mass reporting**: mass sentiment, related coverage in our archive, claims to check, competitor notes.
5. **Argument**: a truth-table check of the reporter's formal argument (valid or invalid, with a counter-example). Validity is about form; the editor still checks the premises.
6. **Decision**: publish, request changes, or reject.

**Risk score (0-100, lower is better)** = stress of the words (35%) + mass sentiment (25%) + evidence gap (25%) + legal exposure (15%). Each part is shown with its reason. Above `REPORT_RISK_MAX` (default 50) only an administrator can publish, with a written reason of at least 20 characters, recorded in the audit log as `decision.publish.override`. The score rates wording and the state of the checks, not the reporter and not whether the claims are true.

**Publishing** is blocked until: history verified; at least one card verified and none disputed or unchecked; sources confirmed; all six legal checks answered with no open issue; label chosen; theory confirmed; rating given; risk within the limit (or an administrator override). Nobody but an administrator can decide their own report.

On publish the article is created with a label line (and sponsor line), conclusions, and the evidence the editors verified; key and support images and any community poll are attached; a payout request becomes an ordinary payout claim for approval on the Payouts page. Audio and video stay in the report archive (the public article has no media player).

## Archive and impression score

A decided report is archived under **Reviewed archive** with an impression score out of 100:
evidence verified 30, variety of sources 15, sources that answered outreach 15, editor rating 20, low risk 15, argument form 5 (rejected reports are capped at 40). The reporter's average is shown on the Reporter tab and to editors on each report, and a reviewed report can be used as the start of a new one (a fork).

## Command line

`python scripts/report_cli.py --help` runs the same commands from a terminal against the core service (see the top of the file).

## Operations

* New tables are created on start: `rpt`, `rpt_commit`, `rpt_ref`, `rpt_media`. Titles, text, messages, files and desk notes are encrypted with the store key like articles.
* Optional setting: `REPORT_RISK_MAX` on the core service (0-100, default 50).
* The web content-security policy gained `media-src 'self'` so staff can play report audio and video.
* Limits: images 600 KB, audio and video 700 KB, 12 files and 6 MB per report, 30 cards, 50,000 characters of text.
