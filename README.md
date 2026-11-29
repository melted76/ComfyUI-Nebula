# ComfyUI-Nebula

GitHub-first discovery radar for ComfyUI video tooling, inspired by [RepoNebula](https://github.com/pierridotite/reponebula). Independent standard-library implementation, not a fork.

## Daily operation (v0.2)

GitHub Actions checks GitHub at **17:15 UTC daily**, or manually via Actions → Nebula radar → Run workflow. No paid model, no user secrets, and **no minimum star requirement**. It evaluates MiniMax H3, OBVPM, Director, audio, motion, first/last frame and video workflow tooling.

- Discovery uses both **\`created:\` and \`pushed:\`** over the latest 90 days.
- Broad result sets are divided recursively into date windows (never silently discarded). Both GitHub's 1,000-result search limit and search/API rate limits are respected.
- README content is inspected to rescue relevant zero-star projects not well described in their repository metadata.
- Reviews up to 300 new and 300 existing repositories per scan, rotating the oldest pending/existing candidates; a persistent queue avoids permanently dropping deferred candidates.
- Each run records search saturation, unresolved windows, backlog, API use, and the reason a README was not reviewed.
- **Coverage may be partial** due to API budgets or outstanding queue entries. A partial report is still useful, but must not be interpreted as exhaustive.

## Output contract

\`data/latest.json\` stays on **schema 1** for the existing "Vigilar nodos H3" automation: \`generated_at\`, \`status\`, \`errors\`, \`limitations\`, \`events\`, \`registry_count\`, \`scanned_count\`, and \`event_count\`. The additional \`coverage\` field reports detailed metrics; \`version\` is \`0.2\`.

\`data/registry.json\` tracks numeric repository IDs and SHA changes. \`data/pending.json\` holds projects not yet evaluated. A dated JSON feed preserves the latest scan for each day.

The assistant reading the feed must inspect upstream README, source code and commit diffs to decide whether a change is **materially** useful. A Git SHA change alone is **not** a recommendation.

### Test locally

\`\`\`shell
python -m unittest discover -s tests -v
GITHUB_TOKEN=<your GitHub Actions token> python radar.py
\`\`\`

**No user workstation is needed** for scheduled runs. The production schedule and the ChatGPT monitoring automation are independent.
