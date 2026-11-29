# ComfyUI-Nebula

GitHub-first discovery radar for ComfyUI video tooling, inspired by [RepoNebula](https://github.com/pierridotite/reponebula). Independent standard-library implementation, not a fork.

Daily GitHub Actions scan at 17:15 UTC. No minimum stars. Tracks repository IDs and default-branch commit SHAs. `data/latest.json` is the current feed; dated reports and `data/registry.json` preserve history. `known.json` seeds the baseline. No paid model or external secrets required.

Consumers must inspect actual changes before reporting: a new SHA is not necessarily a material improvement. Scores are preliminary metadata heuristics, not quality judgments. Check report timestamp and errors; partial or stale results are not evidence of no news. Reddit and official documentation remain supplementary assistant-side sources.

Manual execution: Actions → Nebula radar → Run workflow. Initial deployment and autonomous consumer validation are pending.
