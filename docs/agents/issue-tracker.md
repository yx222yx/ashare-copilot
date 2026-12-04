# Issue tracker: GitHub

Issues and specs for this repo live as GitHub issues (`yx222yx/ashare-copilot`). Use the `gh` CLI for all operations.

## Conventions

- **Create an issue**: `gh issue create --title "..." --body-file <file>` (preferred on Windows PowerShell for multi-line UTF-8 bodies).
- **Read an issue**: `gh issue view <number> --comments`.
- **List issues**: `gh issue list --state open --json number,title,body,labels,comments --jq '[.[] | {number, title, body, labels: [.labels[].name], comments: [.comments[].body]}]'` with appropriate `--label` and `--state` filters.
- **Comment on an issue**: `gh issue comment <number> --body "..."`.
- **Apply / remove labels**: `gh issue edit <number> --add-label "..."` / `--remove-label "..."`.
- **Close**: `gh issue close <number> --comment "..."`.

Infer the repo from `git remote -v`; `gh` does this automatically when run inside a clone.

## Pull requests as a triage surface

**PRs as a request surface: no.** _(Set to `yes` if this repo treats external PRs as feature requests; `/triage` reads this flag.)_

## When a skill says "publish to the issue tracker"

Create a GitHub issue.

## When a skill says "fetch the relevant ticket"

Run `gh issue view <number> --comments`.

## Blocking dependencies

Where supported, link blocking dependencies using GitHub's native issue dependencies endpoint (`gh api --method POST repos/yx222yx/ashare-copilot/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`) AND mirror them in the `## Blocked by` section of each ticket body. A ticket is unblocked when every blocker is closed.
