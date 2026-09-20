---
name: git-review-merge-reminders
description: Remind the user to invite another person to review code after pushing and before creating an MR or PR, while preserving self-merge choice; after a confirmed merge, remind them to delete the source branch and pull the latest main. Use for Git push, MR/PR preparation, merge, and post-merge handoff tasks.
---

# Git Review And Merge Reminders

Apply to any project change, including code and documentation. In this workflow,
publishing a local branch to a remote means push; pull retrieves remote changes.
Merge Request (MR) and Pull Request (PR) are equivalent collaboration steps here.

## Before Creating An MR Or PR

After a successful push and before creating the MR/PR, give one explicit reminder
for that submission to invite another person to review the changes and tests.
If entering the workflow at MR/PR creation, give the reminder then unless it was
already delivered for this submission. If the MR/PR already exists, give the
missed reminder before merging. Do not infer push success from an attempted command.

Suggested wording:

> Before creating this MR/PR, please invite a teammate to review the code and
> verification results. You still retain the choice to merge it yourself.

The reminder is advisory. Do not require a reply, a reviewer assignment, review
completion, or formal approval as an extra gate. Once reminded, continue any
already authorized MR/PR creation or merge. Do not repeatedly remind for the same
submission during retries or follow-up pushes; a new MR/PR gets a new reminder.
Use conversation history and MR/PR identity to track this, without creating a
persistent tracking file. If prior delivery is unknown, give a concise reminder.

Self-merge remains the user's choice within their repository permissions and
existing branch protections. This skill does not authorize bypassing protections
or sending a review request to another person. Only contact or assign reviewers
when the user has authorized that action.

## After Merge

Confirm merge success from the hosting service, actual command result, or the
user's explicit report. A closed MR/PR or successful push alone is not proof of
merge. If status is unknown, report it as unknown rather than claiming completion.

After a confirmed merge, remind the user once to:

- Delete the merged source branch locally and remotely if it still exists.
- Switch to `main` and pull the latest remote `main` before starting new work.

Mention the actual source branch when known; if the remote branch was already
automatically deleted, mention only remaining cleanup. Protect uncommitted work
and any new, unmerged commits. Do not recommend force deletion to bypass a failed
merge check; squash/rebase merges require checking the MR/PR and remaining changes.

Suggested wording:

> The merge is complete. Remember to clean up the merged source branch locally
> and remotely, then switch to main and pull its latest changes before new work.

These are reminders, not instructions to automatically delete branches or update
the working tree. Execute cleanup or synchronization only when authorized by the
user's task or existing instructions. Check the actual repository, remote, branch,
and worktree state first; never delete main or discard unmerged work.

## Reporting

State which reminder was delivered and the verified push/MR/PR/merge status.
Distinguish suggested cleanup from actions actually performed. Creating this
skill itself does not authorize a push, MR/PR, merge, or branch deletion.
