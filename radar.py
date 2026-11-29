"""ComfyUI-Nebula v0.2: GitHub-first, zero-star discovery, standard library only.

Consumers should use data/latest.json (schema 1), inspect the changes themselves,
and never mistake an incomplete crawl for the absence of new tools.
"""
import base64
import datetime as dt
import hashlib
import json
import math
import os
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
TODAY = dt.datetime.now(dt.timezone.utc).date()
TOKEN = os.environ.get("GITHUB_TOKEN", "")
TERMS = [
    "MiniMax H3", "MinimaxH3", "H3MotionContext", "H3 Director",
    "H3 Seed", "H3 latent", "H3 upscale", "OBVPM",
    "H3 audio", "H3 chaining", "H3 workflow", "H3 ref2va",
]
CAPS = {
    "continuity": ["chaining", "chain", "continuity", "context", "extend", "first frame",
                   "last frame", "firstframe", "keyframe", "reference", "ref2va"],
    "audio": ["audio", "lip sync", "lipsync", "voice", "sound"],
    "quality": ["upscale", "latent", "consistency", "cache", "decode"],
    "direction": ["director", "prompt", "timeline", "motion", "camera"],
    "sampling": ["seed", "sampler", "preview"],
}
RELEVANT = re.compile(r"minimax[\s_-]*h3|\bh3\b|obvpm|ref2va|h3motioncontext", re.I)
SEARCH_BUDGET = 180
SEARCH_BUDGET_PER_LANE = 8
CORE_BUDGET = 1100
MAX_NEW = 300
MAX_RECHECK = 300
WINDOW_DAYS = 90
PAGE_SIZE = 100
LEAF_PAGES = 10
MAX_PER_BUCKET = 200


class BudgetExhausted(Exception):
    pass


class Client:
    def __init__(self):
        self.search_count = 0
        self.core_count = 0
        self.readme_count = 0
        self.search_remaining = None
        self.core_remaining = None
        self.last_search = 0.0

    def get(self, path, params=None, search=False, readme=False):
        if search:
            if self.search_count >= SEARCH_BUDGET:
                raise BudgetExhausted("GitHub search budget exhausted")
            # Authenticated GitHub Search API: at most 30 requests/minute.
            wait = max(0, 2.2 - (time.monotonic() - self.last_search))
            if wait:
                time.sleep(wait)
            self.last_search = time.monotonic()
            self.search_count += 1
        else:
            if self.core_count >= CORE_BUDGET:
                raise BudgetExhausted("GitHub core request budget exhausted")
            self.core_count += 1
            if readme:
                self.readme_count += 1
        url = "https://api.github.com/" + path
        if params:
            url += "?" + urlencode(params)
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ComfyUI-Nebula/0.2",
        }
        if TOKEN:
            headers["Authorization"] = "Bearer " + TOKEN
        for attempt in range(3):
            try:
                with urlopen(Request(url, headers=headers), timeout=35) as response:
                    remaining = response.headers.get("X-RateLimit-Remaining")
                    if remaining is not None:
                        if search:
                            self.search_remaining = int(remaining)
                        else:
                            self.core_remaining = int(remaining)
                    return json.load(response)
            except HTTPError as exc:
                if exc.code in (404, 409):
                    raise
                if exc.code not in (403, 429, 500, 502, 503, 504) or attempt == 2:
                    raise
                retry_after = exc.headers.get("Retry-After")
                wait = float(retry_after) if retry_after else (8 * (attempt + 1))
                time.sleep(min(max(wait, 2), 65))
            except URLError:
                if attempt == 2:
                    raise
                time.sleep(3 * (attempt + 1))


def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def halves(first, last):
    """Split inclusive calendar windows into two nonoverlapping inclusive halves."""
    if first >= last:
        return []
    mid = first + dt.timedelta(days=(last - first).days // 2)
    return [(first, mid), (mid + dt.timedelta(days=1), last)]


def metadata_text(repo):
    return " ".join([
        repo.get("full_name") or repo.get("name") or "",
        repo.get("description") or "",
        " ".join(repo.get("topics") or []),
    ]).lower()


def relevance(repo, readme=""):
    meta = metadata_text(repo)
    description = meta + "\n" + readme.lower()
    kinds = sorted(k for k, words in CAPS.items() if any(w in description for w in words))
    anchor_meta = bool(RELEVANT.search(meta))
    anchor_readme = bool(RELEVANT.search(readme))
    stars = max(0, int(repo.get("stargazers_count", repo.get("stars", 0)) or 0))
    points = (35 if anchor_meta else 25 if anchor_readme else 5)
    points += min(25, len(kinds) * 8)
    if readme and anchor_readme and not anchor_meta:
        points += 12
    points += min(5, stars)  # Weak popularity tie-breaker, never a threshold.
    useful = anchor_meta or anchor_readme
    matches = []
    for line in readme.splitlines():
        if RELEVANT.search(line) or any(w in line.lower() for w in ("continuity", "first frame", "upscale")):
            clean = re.sub(r"\s+", " ", line).strip()
            if clean:
                matches.append(clean[:180])
            if len(matches) == 3:
                break
    return points, kinds, useful, matches


def compact(repo):
    return {k: repo.get(k) for k in (
        "id", "full_name", "html_url", "description", "topics", "stargazers_count",
        "pushed_at", "created_at", "default_branch", "archived", "fork",
    )}


def search_discovery(client, found, metrics, limitations, errors):
    first = TODAY - dt.timedelta(days=WINDOW_DAYS - 1)
    # Rotation avoids persistent starvation when a broad query exhausts a budget.
    lanes = [(term, field) for term in TERMS for field in ("created", "pushed")]
    offset = TODAY.toordinal() % len(lanes)
    lanes = lanes[offset:] + lanes[:offset]
    for term, field in lanes:
        lane_calls = 0
        windows = [(first, TODAY)]
        while windows:
            start, end = windows.pop()
            if lane_calls >= SEARCH_BUDGET_PER_LANE or client.search_count >= SEARCH_BUDGET:
                metrics["unresolved_search_windows"] += len(windows) + 1
                limitations.append("Search budget deferred: " + term + " " + field)
                break
            q = (
                '"' + term + '" ComfyUI in:name,description,readme '
                "archived:false fork:true " + field + ":" +
                str(start) + ".." + str(end)
            )
            try:
                result = client.get(
                    "search/repositories",
                    {"q": q, "sort": "updated", "order": "desc",
                     "per_page": PAGE_SIZE, "page": 1},
                    search=True,
                )
                lane_calls += 1
                metrics["search_windows_attempted"] += 1
            except Exception as exc:
                metrics["unresolved_search_windows"] += 1
                errors.append("Search " + q + ": " + str(exc)[:170])
                continue
            total = int(result.get("total_count", 0))
            incomplete = bool(result.get("incomplete_results"))
            for repo in result.get("items", []):
                found[str(repo["id"])] = compact(repo)
            metrics["raw_search_matches"] += len(result.get("items", []))
            saturated = total > MAX_PER_BUCKET or incomplete
            if saturated:
                metrics["saturated_search_windows"] += 1
            if saturated and start < end:
                for win in reversed(halves(start, end)):
                    windows.append(win)
                metrics["split_search_windows"] += 1
                continue
            total_pages = min(LEAF_PAGES, math.ceil(total / PAGE_SIZE))
            if total > LEAF_PAGES * PAGE_SIZE or incomplete:
                metrics["unresolved_search_windows"] += 1
                limitations.append("Unresolved leaf: " + q)
            for page in range(2, total_pages + 1):
                if lane_calls >= SEARCH_BUDGET_PER_LANE or client.search_count >= SEARCH_BUDGET:
                    metrics["unresolved_search_windows"] += 1
                    limitations.append("Pagination deferred: " + q)
                    break
                try:
                    result = client.get(
                        "search/repositories",
                        {"q": q, "sort": "updated", "order": "desc",
                         "per_page": PAGE_SIZE, "page": page},
                        search=True,
                    )
                    lane_calls += 1
                    metrics["search_pages_fetched"] += 1
                    for repo in result.get("items", []):
                        found[str(repo["id"])] = compact(repo)
                    metrics["raw_search_matches"] += len(result.get("items", []))
                    if result.get("incomplete_results"):
                        metrics["unresolved_search_windows"] += 1
                        limitations.append("Incomplete page: " + q)
                except Exception as exc:
                    metrics["unresolved_search_windows"] += 1
                    errors.append("Page " + q + ": " + str(exc)[:170])
                    break
    metrics["unique_found_in_search"] = len(found)


def read_readme(client, name, errors):
    try:
        data = client.get("repos/" + quote(name, safe="/") + "/readme", readme=True)
        raw = base64.b64decode(data["content"])
        return raw[:80000].decode("utf-8", errors="replace")
    except HTTPError as exc:
        if exc.code in (404, 409):
            return ""
        errors.append("README " + name + ": HTTP " + str(exc.code))
        return None
    except BudgetExhausted:
        raise
    except Exception as exc:
        errors.append("README " + name + ": " + str(exc)[:120])
        return None


def observe(repo, old, client, known, errors, limitations):
    name = repo["full_name"]
    if repo.get("archived"):
        return {**(old or {}), "name": name, "status": "archived"}, None
    sha = old.get("sha") if old and old.get("pushed_at") == repo.get("pushed_at") else None
    if not sha:
        branch = repo.get("default_branch")
        if not branch:
            limitations.append("No default branch: " + name)
            return None, None
        try:
            sha = client.get("repos/" + quote(name, safe="/") +
                             "/commits/" + quote(branch, safe=""))["sha"]
        except HTTPError as exc:
            if exc.code in (404, 409):
                limitations.append("Empty/inaccessible branch: " + name)
            else:
                errors.append("Commit " + name + ": HTTP " + str(exc.code))
            return None, None
    changed = not old or old.get("sha") != sha
    readme = ""
    if changed or (old and "readme_hash" not in old):
        readme = read_readme(client, name, errors)
        if readme is None:
            # Don't classify unknown README as irrelevant; retry on next scan.
            limitations.append("README deferred: " + name)
            return None, None
        points, kinds, relevant, excerpts = relevance(repo, readme)
        readme_hash = hashlib.sha256(readme.encode("utf-8")).hexdigest()[:16]
    else:
        points = old.get("score", 0)
        kinds = old.get("capabilities", [])
        relevant = old.get("status") == "active"
        excerpts = old.get("readme_matches", [])
        readme_hash = old.get("readme_hash", "")
    item = {
        "name": name, "url": repo.get("html_url") or
            "https://github.com/" + name,
        "description": repo.get("description"), "stars": repo.get("stargazers_count", 0),
        "sha": sha, "pushed_at": repo.get("pushed_at"),
        "first_seen": old.get("first_seen") if old else str(TODAY),
        "last_seen": str(TODAY),
        "last_checked": dt.datetime.now(dt.timezone.utc).isoformat(),
        "score": points, "capabilities": kinds, "fork": repo.get("fork", False),
        "known": name in known, "status": "active" if relevant else "low_relevance",
        "readme_hash": readme_hash, "readme_matches": excerpts,
    }
    event = None
    if relevant and (not old or changed or (old.get("status") == "low_relevance")):
        kind = ("updated" if old and old.get("status") == "active"
                else "baseline_known" if name in known else "discovered")
        event = {**item, "event": kind,
                 "previous_sha": old.get("sha") if old else None}
    return item, event


def main():
    DATA.mkdir(exist_ok=True)
    old_state = load(DATA / "registry.json", {})
    pending = load(DATA / "pending.json", {})
    known = set(load(ROOT / "known.json", []))
    client = Client()
    errors, limitations, events = [], [], []
    metrics = {
        "search_windows_attempted": 0, "search_pages_fetched": 0,
        "saturated_search_windows": 0, "split_search_windows": 0,
        "unresolved_search_windows": 0, "raw_search_matches": 0,
        "unique_found_in_search": 0, "new_candidates": 0,
        "reviewed_candidates": 0, "dismissed_low_relevance": 0,
        "deferred_candidates": 0,
    }
    found = {}
    search_discovery(client, found, metrics, limitations, errors)
    for rid, repo in found.items():
        if rid not in old_state:
            pending[rid] = repo
    # Keep no-star and README-only matches in pending until evaluated.
    for rid in list(pending):
        if rid in old_state:
            del pending[rid]
    metrics["new_candidates"] = len(pending)
    # Prefer oldest pending before newest, but prioritize metadata matches within age.
    unseen = sorted(pending.items(), key=lambda x: (
        x[1].get("first_queued") or x[1].get("created_at") or "",
        -relevance(x[1])[0],
    ))
    selected_unseen = unseen[:MAX_NEW]
    # Update known repositories and rotate stale registry records.
    by_name = {r["full_name"]: (rid, r) for rid, r in found.items()}
    existing = sorted(old_state.items(), key=lambda x: (
        0 if x[1].get("name") in known else 1,
        0 if x[1].get("pushed_at") != found.get(x[0], {}).get("pushed_at",
                                    x[1].get("pushed_at")) else 1,
        x[1].get("last_checked", ""),
    ))
    rechecked = 0
    for rid, old in existing:
        if rechecked >= MAX_RECHECK:
            break
        name = old["name"]
        repo = found.get(rid)
        if repo is None:
            try:
                repo = compact(client.get("repos/" + quote(name, safe="/")))
            except Exception as exc:
                limitations.append("Cannot recheck " + name + ": " + str(exc)[:100])
                continue
        try:
            updated, event = observe(repo, old, client, known, errors, limitations)
        except BudgetExhausted:
            limitations.append("Core budget reached during existing checks")
            break
        if updated:
            old_state[rid] = updated
            rechecked += 1
            if event:
                events.append(event)
    # If a known repository was never discovered, include it before new candidates.
    for name in sorted(known - set(x["name"] for x in old_state.values())):
        try:
            repo = compact(client.get("repos/" + quote(name, safe="/")))
            rid = str(repo["id"])
            updated, event = observe(repo, old_state.get(rid), client,
                                     known, errors, limitations)
            if updated:
                old_state[rid] = updated
                if event:
                    events.append(event)
                pending.pop(rid, None)
        except BudgetExhausted:
            limitations.append("Core budget reached during known baseline")
            break
        except Exception as exc:
            limitations.append("Known baseline unavailable " + name + ": " +
                               str(exc)[:110])
    checked_new = 0
    for rid, repo in selected_unseen:
        try:
            updated, event = observe(repo, None, client, known, errors, limitations)
        except BudgetExhausted:
            limitations.append("Core budget reached during candidate reviews")
            break
        if updated:
            old_state[rid] = updated
            pending.pop(rid, None)
            checked_new += 1
            if updated["status"] == "low_relevance":
                metrics["dismissed_low_relevance"] += 1
            if event:
                events.append(event)
    events.sort(key=lambda r: (-r["score"], r["name"]))
    metrics["reviewed_candidates"] = checked_new
    metrics["deferred_candidates"] = len(pending)
    metrics["rechecked_existing"] = rechecked
    metrics["api_usage"] = {
        "search_calls": client.search_count, "search_limit": SEARCH_BUDGET,
        "core_calls": client.core_count, "core_limit": CORE_BUDGET,
        "readme_calls": client.readme_count,
        "github_search_remaining": client.search_remaining,
        "github_core_remaining": client.core_remaining,
    }
    if pending:
        limitations.append(str(len(pending)) + " candidates await review")
    if metrics["unresolved_search_windows"]:
        limitations.append("Search coverage incomplete; do not treat empty events as no news")
    report = {
        "schema": 1, "version": "0.2",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "status": "partial" if errors or metrics["unresolved_search_windows"] or pending
                  else "ok",
        "errors": errors[:50],
        "limitations": limitations[:80],
        "events": events,
        "registry_count": len(old_state),
        "scanned_count": rechecked + checked_new,
        "event_count": len(events),
        "coverage": metrics,
    }
    save(DATA / "registry.json", old_state)
    save(DATA / "pending.json", pending)
    save(DATA / "latest.json", report)
    save(DATA / (str(TODAY) + ".json"), report)
    print(json.dumps({
        "version": "0.2", "status": report["status"],
        "registry_count": len(old_state), "event_count": len(events),
        "coverage": metrics, "errors": len(errors), "limitations": len(limitations),
    }))


if __name__ == "__main__":
    main()
