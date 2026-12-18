# Troubleshooting log

Problems met while running this project, with the cause and the fix. Only problems that really happened (or were confirmed by a command) are listed. Planned work and accepted limits are in [KNOWN_ISSUES.md](project/KNOWN_ISSUES.md).

| # | Problem | Area | Status |
|---|---|---|---|
| 1 | [GitHub login cannot open a browser](#1-github-login-cannot-open-a-browser) | WSL, GitHub CLI | Solved |
| 2 | [Lock file script looks frozen](#2-lock-file-script-looks-frozen) | Terraform | Solved |
| 3 | [Compose asks for POSTGRES_PASSWORD](#3-compose-asks-for-postgres_password) | Docker Compose | Workaround; `.env.example` still to be fixed |
| 4 | [Image scan fails in CI](#4-image-scan-fails-in-ci) | Docker, Trivy | Solved |
| 5 | [plan-dev fails without AWS](#5-plan-dev-fails-without-aws) | GitHub Actions | Solved: skipped until AWS is configured |
| 6 | [Pull request: "Head ref must be a branch"](#6-pull-request-head-ref-must-be-a-branch) | GitHub CLI | Solved |

## 1. GitHub login cannot open a browser

**Date:** 2026-12-12

**Symptom**
```text
! Failed opening a web browser at https://github.com/login/device
  exec: "xdg-open,x-www-browser,www-browser,wslview": executable file not found in $PATH
```

**Cause:** the command runs inside WSL (Linux), and no program there can open the Windows browser. The login itself has not failed: the command is still waiting. Pressing `Ctrl+C` cancels it, and the one-time code stops being useful.

**Fix**
1. Leave the terminal open.
2. Open <https://github.com/login/device> in the Windows browser and type the one-time code.
3. Return to the terminal and wait for the success message.

**Check:** `gh auth status` shows the right account.

**Lesson:** in a terminal `Ctrl+C` stops the program. Copy with `Ctrl+Shift+C`. Never share a one-time code.

## 2. Lock file script looks frozen

**Date:** 2026-12-12

**Symptom:** `infra/scripts/update-locks.sh` stays on this line for a long time. After it was interrupted, only one of the three lock files existed.
```text
- Fetching hashicorp/aws 6.75.0 for linux_amd64...
```

**Cause:** the script was downloading, not frozen. It fetches the AWS provider (150 to 180 MB) for five platforms in each of three stacks, about 3 GB in total, and shows no progress bar. It was interrupted during the first stack.

**Fix:** `terraform init` is enough to create a lock file. It downloads the provider for the current platform only, about 170 MB per stack:
```bash
for dir in infra/bootstrap infra/environments/dev infra/environments/prod; do
  terraform -chdir="$dir" init -backend=false -input=false
done
```
This is enough for CI, which runs on the same platform (linux_amd64). A lock file holds two checksum types: `zh:` covers the downloaded zip, for every platform, and `h1:` covers the unpacked provider, here for linux_amd64 only.

**On a Mac, Windows or ARM computer:** run the loop above once before anything else. It adds the missing `h1:` line for that platform; commit that change. Without it, `terraform validate` fails because the unpacked provider matches no recorded checksum. Running the full script once adds five platforms at the same time.

**Check (linux_amd64, or after the step above):** run the loop again with `-lockfile=readonly`, as CI does, then `terraform validate` in each folder. All three stacks passed with provider 6.75.0.

**Lesson:** `Ctrl+Z` pauses a program, it does not end it. `jobs` lists paused programs and `kill %1` ends the first one.

## 3. Compose asks for POSTGRES_PASSWORD

**Date:** 2026-12-12

**Symptom:** after copying `.env.example` to `.env`, as `docker-compose.yml` says, Compose refuses to start because `POSTGRES_PASSWORD` is not set.

**Cause:** `docker-compose.yml` needs `POSTGRES_PASSWORD`, but `.env.example` does not list it.

**Fix:** create `.env` with a random password. This replaces an existing `.env`, so use it only for a first setup:
```bash
(umask 077; printf 'POSTGRES_PASSWORD=%s\nINCIVRA_SESSION_COOKIE_SECURE=false\n' "$(openssl rand -hex 24)" > .env)
chmod 600 .env   # only you can read it, even if the file already existed
```
**Warning:** PostgreSQL stores the password when its data volume is first created. If the stack has already run, a new password in `.env` does not change the stored one and the login fails. Keep the old `.env` in that case.

`INCIVRA_SESSION_COOKIE_SECURE=false` is for plain HTTP on your own computer only.

**Check:** `docker compose config -q && echo OK` prints `OK`, and `git check-ignore .env` prints `.env`.

**Lesson:** an example settings file must contain every required setting.

**Status:** fixed on 2026-12-15 UTC (issue #18, PR #19): `.env.example` now lists `POSTGRES_PASSWORD`. The steps above are still right for an older checkout.

## 4. Image scan fails in CI

**Date:** 2026-12-12

**Symptom:** the `image` check fails. Trivy lists 14 HIGH vulnerabilities that already have a fix.

**Cause:** 9 were in operating system packages of the base image, and 5 in Python packages that were removed together with pip.

**Fix:** the runtime stage of the `Dockerfile` now installs the available OS updates and removes pip, which is needed only while building (pull request #6).

**Check:** the `image` check passes. Locally, this command ends with exit code 0:
```bash
trivy image --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 incivra:0.5.1
```

**Lesson:** do not ship tools the application does not need at run time. New vulnerabilities are published all the time, so this check can fail again without a code change.

## 5. plan-dev fails without AWS

**Date:** 2026-12-12

**Symptom**
```text
Input required and not supplied: aws-region
```

**Cause:** the job signs in to AWS to show what would change, but the AWS account and the repository variables are not set up yet.

**Fix:** the job now runs only when the `AWS_PLAN_ROLE_ARN_DEV` repository variable is set. It starts again by itself after the AWS setup.

**Check:** `gh pr checks` shows `plan-dev` as skipped and `static` as passed.

**Lesson:** a check that is always red teaches people to ignore red. Skipped is not passed: until AWS is ready, no plan has been tested.

## 6. Pull request: "Head ref must be a branch"

**Date:** 2026-12-13

**Symptom:** `gh pr create` fails, and running it again gives the same error.
```text
pull request create failed: GraphQL: Head sha can't be blank, Base sha can't be blank,
No commits between release/0.5.1 and docs/licence-and-security-policy, Head ref must be a branch
```

**Cause:** the branch had commits on the local machine but had not been pushed. A pull request is created on GitHub, and GitHub did not have that branch.

**Fix:** push first, then create the pull request:
```bash
git push -u origin docs/licence-and-security-policy
```

**Check:** `git status -sb` shows `...origin/<branch>` next to the branch name, so the branch has an upstream on GitHub.

**Lesson:** read an error before running the same command again. The same input gives the same error.

## Template for a new entry

```text
## N. Short title
**Date:**
**Symptom:** the exact message or behaviour
**Cause:** proven cause, or "hypothesis" if not proven
**Fix:**
**Check:** the command that proves it works
**Lesson:**
```
