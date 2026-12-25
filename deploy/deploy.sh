#!/usr/bin/env bash
# Deploy the newest uat/all on the Azure server, safely. Run by the nightly timer (deploy/systemd/), by the admin
# panel's Deploy now button (through deploy/request.py), or by hand:
#     sudo systemctl start campusyamu-deploy        (deploy now; the log: journalctl -u campusyamu-deploy)
# See docs/DEPLOY.md.
#
#   1. Fetch uat/all. Nothing new: stop (no rebuild, no restart).
#   2. Move to the new commit only as a fast-forward, and only if git can do it without touching a file changed on
#      the server (the app writes data/cache/ while it runs): otherwise stop and leave everything as it is.
#   3. Give data/ and outputs/ back to the app's user, rebuild and restart (the old containers keep serving until
#      the new image is built), and re-fill Neo4j when the course data changed.
#   4. Health check. Any failure after step 2: go back to the previous commit and start that again, so the old
#      version keeps running and the next night tries again.
#
# Every run writes deploy/state/status.json (the latest result) and adds a line to deploy/state/history.log. While it
# works, deploy/state/running.json says which step it is at. The containers can't write to deploy/state/ (they can to
# outputs/), so nothing in them can redirect or fake what the server writes. At the end deploy/check.py refreshes
# deploy/state/pending.json (what is new on uat/all).
# DEPLOY_EXPECT: deploy only if this is still the newest commit (the one the admin saw). DEPLOY_BY: who asked for it.
# Settings (environment, for tests and other servers): DEPLOY_DIR, DEPLOY_BRANCH, DEPLOY_APP_UID, DEPLOY_HEALTH_URL,
# DEPLOY_WEB_URL, DEPLOY_MAKE, DEPLOY_SUDO, DEPLOY_HEALTH_TRIES.

set -uo pipefail

main() {
    local dir="${DEPLOY_DIR:-$HOME/campusyamu}"
    local branch="${DEPLOY_BRANCH:-uat/all}"
    local app_uid="${DEPLOY_APP_UID:-999}"
    local health_url="${DEPLOY_HEALTH_URL:-http://127.0.0.1:8780/v1/health}"
    local web_url="${DEPLOY_WEB_URL:-http://127.0.0.1:8770/config.js}"
    local make="${DEPLOY_MAKE:-make}"
    local sudo="${DEPLOY_SUDO-sudo}"
    local tries="${DEPLOY_HEALTH_TRIES:-30}"

    local expect="${DEPLOY_EXPECT:-}"
    local here code                                          # here: found before the update can replace this file
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

    cd "$dir" || { echo "deploy: no project folder at $dir"; return 1; }
    mkdir -p deploy/state outputs/deploy                     # outputs/deploy: where the admin API leaves its requests
    exec 9>deploy/state/.lock
    if ! flock -n 9; then
        echo "deploy: another deploy is running; skipping"
        return 0
    fi
    trap 'finish failed "stopped before it was done; the next deploy starts over" "${current:-}" "${target:-}"
          rm -f deploy/state/running.json; exit 1' TERM INT HUP

    update
    code=$?
    rm -f deploy/state/running.json
    exec 9>&-                                                # check.py takes the lock itself
    [[ -f "$here/check.py" ]] && python3 "$here/check.py"    # its own problems never change the deploy's result
    return "$code"
}

# The deploy itself, holding the lock. Uses main's variables.
update() {
    local on
    step fetching
    on="$(git rev-parse --abbrev-ref HEAD)"
    if [[ "$on" != "$branch" ]]; then
        finish blocked "the server is on branch $on, not $branch: check out $branch first" "" ""
        return 1
    fi
    if ! git fetch --quiet origin "$branch"; then
        finish failed "could not fetch $branch from GitHub (network?)" "" ""
        return 1
    fi

    # A deploy cut off halfway (stopped, or the server went down) left the new code here without building it: go back
    # to the commit it came from, so this run does it again instead of finding "nothing new".
    if [[ -f deploy/state/unfinished ]]; then
        echo "deploy: the last deploy was cut off: starting over from $(cat deploy/state/unfinished)"
        if ! git reset --quiet --keep "$(cat deploy/state/unfinished)"; then
            finish blocked "could not go back to where the cut-off deploy started: check the server" "" ""
            return 1
        fi
        rm -f deploy/state/unfinished
    fi

    local current target
    current="$(git rev-parse HEAD)"
    target="$(git rev-parse "origin/$branch")"
    if [[ "$current" == "$target" ]]; then
        finish up_to_date "already on the newest $branch" "$current" "$current"
        return 0
    fi
    if [[ -n "$expect" && "$expect" != "$target" ]]; then
        finish blocked "$branch changed after you checked it: check for changes again, then deploy" "$current" "$target"
        return 1
    fi
    if ! git merge-base --is-ancestor "$current" "$target"; then
        finish blocked "$branch on GitHub does not continue from the server's commit (history rewritten?): fix by hand" \
            "$current" "$target"
        return 1
    fi

    local changed merge_out rolling_back=""
    changed="$(git diff --name-only "$current" "$target")"
    echo "deploy: $(short "$current") -> $(short "$target") ($(wc -l <<<"$changed" | tr -d ' ') files changed)"
    echo "$current" >deploy/state/unfinished                 # removed once this version, or the old one, is settled
    if ! merge_out="$(git merge --ff-only --quiet "$target" 2>&1)"; then
        rm -f deploy/state/unfinished
        echo "$merge_out"
        finish blocked "files changed on the server would be overwritten: $(conflicts "$merge_out")" "$current" "$target"
        return 1
    fi

    if ! start_app "$changed"; then
        echo "deploy: the new version did not start; going back to $(short "$current")"
        rolling_back=1
        git reset --quiet --keep "$current" && rm -f deploy/state/unfinished
        if start_app "$changed"; then
            finish rolled_back "the new version failed to start; the previous one is running again" "$current" "$target"
        else
            finish failed "the new version failed and the previous one did not start again either: check the server" \
                "$current" "$target"
        fi
        return 1
    fi
    rm -f deploy/state/unfinished
    docker image prune -f >/dev/null 2>&1 || true            # old images take disk space
    finish deployed "now on $(short "$target")" "$current" "$target"
}

# Fix ownership, rebuild, restart, re-seed when needed, check health. $1 = the files changed by the update.
# The seed runs after docker-up so it uses the image just built (its code), with the data/ folder on the server.
start_app() {
    $sudo chown -R "$app_uid:$(id -gn)" data outputs && $sudo chmod -R g+rwX data outputs || return 1
    step building
    $make docker-up || return 1
    if grep -qE '^(data/(processed|raw|reference)/|src/campusyamu/neo4j_seed)' <<<"$1"; then
        echo "deploy: course data changed: re-filling Neo4j"
        step refilling
        $make docker-seed || return 1
    fi
    step checking
    healthy
}

# Say what the deploy is doing now: $1 = fetching, building, refilling or checking ("rolling_back" once it goes back).
step() {
    STEP="${rolling_back:+rolling_back}" NAME="$1" TO="${target:-}" STARTED="${started:=$(date -Iseconds)}" python3 -c '
import json, os
data = {"step": os.environ["STEP"] or os.environ["NAME"], "to": os.environ["TO"] or None,
        "started_at": os.environ["STARTED"], "by": os.environ.get("DEPLOY_BY") or None}
with open("deploy/state/running.json.tmp", "w") as f:
    json.dump(data, f, indent=1)
os.replace("deploy/state/running.json.tmp", "deploy/state/running.json")
'
}

healthy() {
    local i
    for ((i = 1; i <= tries; i++)); do
        if curl -fsS --max-time 5 "$health_url" | grep -q '"ok":true' && curl -fsS --max-time 5 -o /dev/null "$web_url"
        then
            return 0
        fi
        sleep 2
    done
    echo "deploy: health check failed ($health_url, $web_url)"
    return 1
}

conflicts() {     # the file names git lists in a refused merge, on one line
    awk '/^\t/ {sub(/^\t/, ""); printf "%s%s", sep, $0; sep=", "}' <<<"$1"
}

short() { git rev-parse --short "$1"; }

# Record the result: $1 status, $2 message, $3 from-commit, $4 to-commit.
finish() {
    local status="$1" message="$2" from="${3:-}" to="${4:-}" now
    now="$(date -Iseconds)"
    echo "deploy: $status: $message"
    printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$now" "$status" "${from:0:9}" "${to:0:9}" "$message" "${DEPLOY_BY:-}" \
        >>deploy/state/history.log
    STATUS="$status" MESSAGE="$message" FROM="$from" TO="$to" NOW="$now" BRANCH="${branch:-}" python3 -c '
import json, os
keys = ("status", "message", "from", "to", "branch")
data = {k: os.environ[k.upper()] or None for k in keys}
data["at"] = os.environ["NOW"]
data["by"] = os.environ.get("DEPLOY_BY") or None      # the admin who pressed the button; none: nightly or by hand
with open("deploy/state/status.json.tmp", "w") as f:
    json.dump(data, f, indent=1)
os.replace("deploy/state/status.json.tmp", "deploy/state/status.json")
'
}

main "$@"
