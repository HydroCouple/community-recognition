# HydroCouple Community

Welcome! This repository holds the contributors table for **openswmm.engine** and the recognition bot that keeps it up to date.

- **[CONTRIBUTORS.md](./CONTRIBUTORS.md):** everyone who has earned a [HydroCouple badge](https://github.com/HydroCouple/openswmm.engine/blob/develop/BADGES.md).
- **How badges work:** see [BADGES.md](https://github.com/HydroCouple/openswmm.engine/blob/develop/BADGES.md) in the engine repository.
- **To opt out:** open a pull request adding yourself to [`awards/optout.toml`](./awards/optout.toml).

---

## How the bot works

The bot proposes badges, and people award them. A badge reviewer approves each week's proposals by merging the bot's pull request. The bot itself can't award anything: `main` is protected, and the bot has no way around that protection.

1. **Detect** (`.github/workflows/detect.yml`, daily). The bot reads activity in `openswmm.engine` through the GitHub API and applies the rules in [`badges/rules.toml`](./badges/rules.toml). It adds any badges people have proposed in [`awards/manual.toml`](./awards/manual.toml). It then leaves out anything already awarded, rejected, held, revoked, or opted out, anything earned by a bot account, and any badge not listed in the engine's `BADGES.md`. What remains goes into one pull request from the `awards/pending` branch.
2. **Review** (`.github/workflows/review-commands.yml`). A badge reviewer can comment `/reject @login badgeKey <reason>` or `/hold @login badgeKey` on that pull request. The bot updates the branch and replies.
3. **Award.** A badge reviewer merges the pull request.
4. **Congratulate** (`.github/workflows/notify.yml`). After the merge, the bot leaves one note of congratulations on each pull request, issue, or discussion that earned a badge. Pull requests labelled `no-notify`, such as the first catch-up run, are skipped.

Badge reviewers are the members of the `recognition-reviewers` team; the Chief Scientist is one by office. Under the Foundation's Bylaws (Section 8.1), the Community Recognition Framework is within the Executive Director's authority, exercised directly and through the Maintainers. The Executive Director therefore decides who is on the bot's teams, together with the Chief Scientist, a Maintainer by office (Section 4.5); the Executive Director has the final say.

### Files

| Path | What it is | Written by |
|---|---|---|
| `awards/log.jsonl` | Every badge awarded, with its evidence. Entries are only ever added | The bot, through the award pull request |
| `awards/rejected.jsonl` | Rejected proposals, with reasons | The bot, on a reviewer's `/reject` |
| `awards/held.jsonl` | Deferred proposals | The bot, on a reviewer's `/hold` |
| `awards/manual.toml` | Badges proposed by people | Project members, by pull request |
| `awards/revoked.toml` | Badges removed by decision of the Executive Director | The Executive Director |
| `awards/optout.toml` | People who have left the table | The person opting out |
| `badges/rules.toml` | Detection rules | Reviewed by the Executive Director |
| `CONTRIBUTORS.md` | The table itself | The bot |

The list of badges lives in the engine's `BADGES.md`, and the bot proposes only badges listed there.

### The badge scroll

To list the badges awarded between two Confluences:

```sh
python -m recognition scroll --since 2027-03-01 --until 2027-09-01 --out scroll.md
```

The award date is the date the approving merge reached `main`, taken from git history.

### The engine's AUTHORS.md

The bot also generates the engine's `AUTHORS.md`, the record of everyone whose work has been merged (CONTRIBUTING.md section 5 in the engine). It isn't part of the weekly cycle: the release manager runs it at each release and commits the result to the engine by hand, so the bot still never writes to the engine.

```sh
GITHUB_TOKEN=... python -m recognition authors --engine ../openswmm.engine           # fill the GENERATED blocks
GITHUB_TOKEN=... python -m recognition authors --engine ../openswmm.engine --check   # exit 1 if they're out of date
```

People are identified and listed by GitHub username, and no email address is read or recorded. A contributor is the author or a co-author of a merged pull request whose merge commit is in the engine checkout's `HEAD` (or `--rev`), so fetch first. Co-authors are the `Co-authored-by` trailers GitHub links to an account, as for badges. The engine's `authors.toml` adds credit for work merged under someone else's commit or outside a pull request, and its `ROSTER.md` gives the roles. Accounts in `[bots]` here are left out, and `[aliases]` applies, so AUTHORS.md and the badges agree on who is who. The command warns about anyone without a row in `CLA-SIGNATORIES.md`.

### Issues filed for someone else

An issue opened for the person who found the problem names them on its own line: `Reported by: @handle` (the field is set under `[issues]` in `badges/rules.toml`). Issue badges then go to that person, and neither they nor the person who filed the issue may apply the badge label.

---

## Running locally

The bot uses only the Python standard library (3.11 or later).

```sh
python -m unittest discover -s tests      # run the tests
GITHUB_TOKEN=... python -m recognition detect --repo-dir . --out-body body.md   # a detection run
```

`detect` writes its proposals into the working tree. Discard them with `git checkout -- .` if you're only looking. On macOS with Python from python.org, you may need to run `Install Certificates.command` first, or set `SSL_CERT_FILE=/etc/ssl/cert.pem`.

---

## Setup (organization administrators)

These steps need the organization's infrastructure scope. They follow the adoption of the Community Recognition Framework and the merge of `BADGES.md` into the engine's default branch, `develop` (set by `engine_branch` in `badges/rules.toml`).

1. **Teams.** Create `executive-director` (the Executive Director and the Chief Scientist), `pumpstation`, `interceptor`, `trunk`, and `recognition-reviewers` (the Chief Scientist and the other badge reviewers). The bot reads them to check who applied a label and who may approve badges, and it stops with an error if one is missing. `pumpstation`, `interceptor`, and `trunk` may be empty. Give `@cbuahin`, `executive-director`, `recognition-reviewers`, and `pumpstation` write access to this repository; `.github/CODEOWNERS` lines naming anyone without write access are ignored.
2. **GitHub App.** Create an organization-owned App named `hydrocouple-recognition`, with no webhook, and these permissions:
   - Repository: Contents (read and write), Pull requests (read and write), Issues (read and write), Discussions (read and write), Metadata (read).
   - Organization: Members (read).

   Install it on `community-recognition` and `openswmm.engine` only.
3. **This repository.** In `HydroCouple/community-recognition`, add the App ID as the repository variable `RECOGNITION_APP_ID`, and its private key as the secret `RECOGNITION_APP_KEY`.
4. **Protect `main`** with a ruleset:
   - Require a pull request with code-owner review.
   - Require the status check `CI / test`.
   - Block force pushes and deletion.
   - Add **one bypass actor**: the organization-admin role, for the Executive Director as the only organization owner. GitHub doesn't let anyone approve their own pull request, and `.github/CODEOWNERS` names only the Executive Director for the bot code, rules and workflows. Never add the App or any team.

   Leave `awards/pending` unprotected; the bot force-pushes it.
5. **Engine protection.** Make sure the engine's rulesets don't list the App as a bypass actor. The App has Contents write, but it only ever writes to this repository.
6. **Labels and templates.**
   - In this repository, create `no-notify`.
   - In the engine, create the badge labels listed in `BADGES.md`: `reproducer-confirmed`, `mass-balance`, `stability`, `memory-leak`, `caught-pre-release`, `refactor`, `lid-gi`, `docs-fix`, `rfc-accepted`, and `roadmap`.
   - Add a pull request template to the engine (`.github/pull_request_template.md`) with a `Referred by: @handle` line.
7. **Make the repository public** before the first award pull request is merged, so contributors can see the table and opt out.
8. **Catch-up run.** Run **Detect badges** by hand with **backfill** checked. A badge reviewer reviews the large pull request it opens: spot-check each badge type, `/reject` mistakes, and adjust any rule that misfires in `badges/rules.toml`. Then merge it. No one is notified for this run.
9. **Weekly.** From then on the bot updates the award pull request daily, and a badge reviewer reviews it each week.

---

## Known limits

- **Team membership is checked when the bot runs.** GitHub keeps no membership history, so a label applied by someone who has since left the Trunk team no longer counts.
- **Very large items are truncated.** The bot reads the first 100 changed files in a pull request, the first 50 label events, and the first 100 comments in a discussion, each with up to 50 replies.
- **Full history every run.** Each run rescans everything. That's fine at the project's current size; if API rate limits become a problem, an incremental lookback can be added.
- **Who may propose which badge** in `awards/manual.toml` is checked through code-owner review of that file, not in code.
- **Unit Conversion is off** until the engine has translation files to watch.
- **The lab isn't watched yet.** Rating Curve and Field Guide are off. To add `openswmm.lab`, install the App there, add it to `repos` in `badges/rules.toml`, and turn those two rules back on.
- **AI-authored pull requests.** When an AI agent opens a pull request, the people with commits in it are credited, and the agent is not.
- **One person, several accounts.** Accounts belonging to the same person can be merged under `[aliases]` in `badges/rules.toml`.
