---
type: how-to
tags: [github, git, history-rewrite, repo-migration, gh-cli, graphql, privacy]
created: 2026-12-01
last_verified: 2026-12-01
status: current
---

# Renaming a GitHub repo and actually purging a commit (issues preserved)

Request: rename `txtsamu/claude-research` to `txtsamu/homelab-research`, and
remove one note from that repo's history completely. That note had already been
removed with `git reset` plus a force-push earlier in the day, so the question
was whether the deletion was real.

It was not. This is the recipe that made it real without losing the issue
tracker.

## Time estimate

About 16 minutes of wall clock, measured (17:47:46 first backup to 18:03
verify), most of it spent transferring 29 issues one at a time and confirming
numbers. No long builds or waits.

| Step | Time | Basis |
|---|---|---|
| Backup tar of the clone | under 1 s | measured, 3.7 MB |
| Dump issues and labels | ~5 s | measured |
| Create repo, push master | ~40 s | measured |
| Create 5 missing labels | ~5 s | measured |
| Transfer 29 issues, 1 s apart | ~2 min | measured |
| Delete old repo and confirm 404 | ~30 s | measured, plus edge-cache delay |
| Rename dir, update refs, commit, push | ~4 min | measured, includes gitleaks hook |

## The core finding

A force-push removes a commit from every branch, but GitHub keeps the object
addressable by SHA. After the reset and force-push, an anonymous request still
served the content:

```bash
curl -s -o /dev/null -w '%{http_code}\n' \
  https://api.github.com/repos/txtsamu/claude-research/commits/<sha>        # 200
curl -s -o /dev/null -w '%{http_code}\n' \
  https://raw.githubusercontent.com/txtsamu/claude-research/<sha>/<file>   # 200
curl -s -o /dev/null -w '%{http_code}\n' -L \
  https://github.com/txtsamu/claude-research/commit/<sha>                 # 503
```

`git reflog expire --expire=now --all && git gc --prune=now` cleans the *local*
clone only. There is no API to prune the server side. GitHub's documented
options are a support request or deleting the repository, and recreating is the
only self-serve route.

## Step 1: back up before touching anything

```bash
cd ~ && tar czf /tmp/opencode/claude-research-backup-$(date +%Y%m%d-%H%M%S).tgz claude-research
```

Then confirm the local clone no longer holds the object at all:

```bash
cd ~/claude-research
git rev-list --objects --all | grep -i <removed-file-fragment>   # none
git count-objects -v                                            # pack only
git cat-file -t <sha>                                           # fatal: Not a valid object name
```

## Step 2: inventory what deletion would destroy

```bash
gh api repos/txtsamu/claude-research --jq '{description,has_wiki,has_projects,stargazers_count}'
gh api 'repos/txtsamu/claude-research/issues?state=all&per_page=100' \
  --jq '{issues:length, comments:([.[].comments]|add), numbers:([.[].number]|sort|@csv), prs:([.[]|select(.pull_request)]|length)}'
```

Result here: 29 issues, 33 comments, numbers 1 through 29 contiguous, zero pull
requests, 5 stars, wiki enabled. That combination is what made preserving the
tracker possible: an empty destination plus contiguous ascending transfers
reproduces the same numbers.

## Step 3: create the replacement repo

```bash
gh repo create txtsamu/homelab-research --public \
  --description "AI homelab research notes and tutorials"
```

Do not use `--source=.` here; the local clone still points at the old remote and
gets re-pointed after the issues are safe.

## Step 4: recreate the label vocabulary first

Labels that do not exist in the destination are dropped by the transfer, so
create them from a dump:

```bash
gh api repos/txtsamu/claude-research/labels --paginate > labels.json
python3 -c "
import json
for x in json.load(open('labels.json')):
    print(x['name']+'\t'+x['color']+'\t'+(x.get('description') or ''))
" | while IFS=$'\t' read -r name color desc; do
  gh api -X POST repos/txtsamu/homelab-research/labels \
    -f name="$name" -f color="$color" -f description="$desc" >/dev/null
done
```

GitHub's default labels (`bug`, `documentation`, `question`, ...) already exist
in the new repo, so skip those or the POST returns 422.

## Step 5: transfer issues with GraphQL, in ascending order

The REST endpoint 404s even with admin on both repos and a valid issue:

```bash
gh api -X POST repos/txtsamu/claude-research/issues/1/transfer \
  -f new_repo=homelab-research -f new_repo_owner=txtsamu
# {"message": "Not Found"}  <- misleading, the repo and issue both resolve
```

GraphQL `transferIssue` works and keeps the author, the comments, the
timestamps and the state:

```bash
dst=$(gh api repos/txtsamu/homelab-research --jq .node_id)
for n in $(seq 1 29); do
  iss=$(gh api repos/txtsamu/claude-research/issues/$n --jq .node_id)
  gh api graphql -f query='mutation($issueId: ID!, $repositoryId: ID!) {
    transferIssue(input: {issueId: $issueId, repositoryId: $repositoryId}) {
      issue { number }
    }
  }' -f issueId="$iss" -f repositoryId="$dst"
  sleep 1
done
```

Numbers are preserved because the destination was empty and the loop runs in
ascending order. Do not parallelize it, and do not skip issues, or the numbering
shifts and every `owner/repo#N` reference in old notes breaks.

## Step 6: verify before deleting the source

```bash
gh api 'repos/txtsamu/homelab-research/issues?state=all&per_page=100' \
  --jq '{issues:length, comments:([.[].comments]|add), numbers:([.[].number]|sort|@csv)}'
# {"comments":33,"issues":29,"numbers":"1,2,...,29"}
gh api repos/txtsamu/homelab-research/issues/29/comments --jq '[.[].user.login]|@csv'
# "cfloinc","txtsamu","cfloinc","cfloinc","txtsamu"   <- authorship survived
gh api 'repos/txtsamu/claude-research/issues?state=all' --jq 'length'   # 0
```

Expect a stale cache for a minute: right after the loop the destination listing
reported 27 issues, and a direct fetch of `/issues/28` and `/issues/29` returned
them correctly. Re-query before believing a short count.

## Step 7: push the clean history, then delete

```bash
cd ~/claude-research
git remote set-url origin https://github.com/txtsamu/homelab-research.git
git push -u origin master
gh repo delete txtsamu/claude-research --yes
```

Confirm all three angles are gone (they were still 200 for a few seconds through
the edge cache, hence the retry):

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://api.github.com/repos/txtsamu/claude-research/commits/<sha>   # 404
curl -s -o /dev/null -w '%{http_code}\n' https://raw.githubusercontent.com/txtsamu/claude-research/<sha>/<file> # 404
curl -s -o /dev/null -w '%{http_code}\n' -L https://github.com/txtsamu/claude-research                          # 404
```

## Step 8: rename the clone and fix the references

```bash
cd ~ && mv claude-research homelab-research
grep -rn "claude-research" ~/.config/opencode/AGENTS.md ~/.claude/CLAUDE.md ~/CLAUDE.md
```

The standing session-note instructions hardcode the clone path, so they break
silently if only the directory moves. Update those three files, plus inside the
repo:

```bash
sed -i 's|txtsamu/claude-research|txtsamu/homelab-research|g;
        s|~/claude-research|~/homelab-research|g;
        s|/home/moo/claude-research|/home/moo/homelab-research|g' <changed files>
```

Targeted prefixes matter. A blanket `s/claude-research/homelab-research/g`
also rewrites the Forgejo mirror path (`samu/claude-research` on the homelab)
and the stale evomem copy (`/root/evomem-kb/claude-research` on warp), both of
which kept the old name and are not this GitHub repo.

Also match the old repo settings, since `gh repo create` has its own defaults:

```bash
gh api -X PATCH repos/txtsamu/homelab-research -F has_wiki=true
```

## Gotchas

- **`--disable-wiki` on create is not the same as "the old repo had no wiki".**
  Match settings explicitly instead of assuming.
- **Pinning a repository has no API.** The GraphQL `pinItem` mutation no longer
  exists (`Field 'pinItem' doesn't exist on type 'Mutation'`); the only pin
  mutations left are `pinIssue`, `pinIssueComment` and `pinEnvironment`.
  Pinned repos are profile UI only: `github.com/<user>` -> "Customize your
  pins" -> tick the repo -> "Save pins".
- **Stars and the fork network do not survive recreation.** The new repo starts
  at zero; there is no migration path.
- **`gh repo create` returns `size: 0`** right after a push. It is computed
  asynchronously; the file listing is the reliable check.
- **`gh api` listing is eventually consistent.** A count taken immediately after
  many writes can be short. Verify individual objects directly.

## What was not verified

- Whether the deleted repo's **wiki** had pages. It is a separate git repo
  (`<repo>.wiki.git`) and it went with the repository. It was not checked before
  deletion, so if content existed there, it is gone. On a notes repo of this age
  the wiki was very likely unused, but that is an assumption, not a check.
- Whether any external site cached the removed note. GitHub's copies are gone;
  search engines and archive services are outside this recipe.
- GitHub support's ability to prune an unreachable object without a recreation.
  That path was not attempted, so the "only self-serve route" claim is based on
  the documentation, not on a test.

## References

- https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository
- https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/transferring-an-issue-to-another-repository
- https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-repository-languages
- https://docs.github.com/en/account-and-profile/setting-up-and-managing-your-github-profile/customizing-your-profile/pinning-items-to-your-profile
- https://docs.github.com/en/graphql/reference/mutations#transferissue

Related: [[claude-research-secrets-history-rewrite]],
[[home-directory-cleanup-evomem-bridge-hook-coupling]].
