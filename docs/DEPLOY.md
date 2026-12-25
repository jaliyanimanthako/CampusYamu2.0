# Deploying to the Azure server

The server (`campusyamu-vm`, user `azureuser`, folder `~/campusyamu`) runs the branch **`uat/all`**.
Branches move up like this: `dev/jaliya`, `dev/chathura` → `dev/all` → `uat/all` (the server) → `main` (later).

```
pull request into uat/all ──► GitHub runs the tests ──► merge ──► every night at 23:00 (Sri Lanka time) the
                              (Python tests,                       server fetches uat/all and, if there is
                               Front-end build)                    something new, rebuilds and restarts
```

- **GitHub never connects to the server.** The server pulls from GitHub, which works because the repository is public. No SSH key or runner is stored in GitHub.
- **A merge goes live at 23:00 that night.** To deploy sooner, use "Deploy now" below.
- The script is [deploy/deploy.sh](../deploy/deploy.sh). The timer that runs it is in [deploy/systemd/](../deploy/systemd/). Its tests are in [tests/test_deploy_script.py](../tests/test_deploy_script.py).

## What one run does

1. It fetches `uat/all`. If nothing is new, it stops: no rebuild and no restart.
2. It moves the server to the new commit, but only as a fast-forward and only if no file changed on the server would be overwritten. Otherwise it stops and leaves everything as it was ("blocked").
3. It gives `data/` and `outputs/` back to the app's user (uid 999), then runs `make docker-up`. The old containers keep serving until the new image is built.
4. If course data changed (`data/processed`, `data/raw`, `data/reference` or `src/campusyamu/neo4j_seed`), it re-fills Neo4j with `make docker-seed`.
5. It checks health: the API must answer `/v1/health` with `"ok":true`, and the web app must serve `/config.js`.
6. If step 3, 4 or 5 fails, it goes back to the previous commit and starts that version again ("rolled_back"). The next night it tries again.

If a run is cut off halfway (stopped by hand, or the server went down), the next run goes back to the commit it started from and does the deploy again.

## Deploy from the admin panel

> The server side and the admin API ([ADMIN_API.md, section 16](ADMIN_API.md#16-deploy)) are built. The Deploy card in `/ctrl` comes next.

The panel runs in a container, and a container must never control Docker. So it only leaves a request, and the server does the work:

```
admin panel ──► outputs/deploy/request.json ──► campusyamu-deploy-request.path (systemd, sees it at once)
                                                      └─► deploy/request.py ──► deploy/check.py    look for changes
                                                                            └─► deploy/deploy.sh   the same run as at 23:00
```

- **Check for changes** writes `deploy/state/pending.json`: the new commits, and what must be done by hand first (new migrations, new settings, changed systemd files). It changes nothing.
- **Deploy now** deploys only the commit the admin saw. If `uat/all` has moved since, the result is `blocked`, with the message "check for changes again".
- The request can't choose a branch or run any other command. One older than 15 minutes only checks.
- Containers can't write to `deploy/state/`. The admin API sees it read-only.
- Turn the buttons off: `sudo systemctl disable --now campusyamu-deploy-request.path`. The nightly deploy is not affected.

## Results

Every run writes `deploy/state/status.json` (the latest result) and adds a line to `deploy/state/history.log`.

| status | meaning | what to do |
|---|---|---|
| `deployed` | the new commit is running | nothing |
| `up_to_date` | nothing new on `uat/all` | nothing |
| `blocked` | nothing was changed, for the reason in the message | see "When it is blocked" below |
| `rolled_back` | the new version failed to build or start; the previous one is running again | read the log, fix it on a dev branch, merge again |
| `failed` | could not fetch from GitHub, or the previous version did not start again either | check the server now: `docker compose ps`, then the log |

## On the server

```bash
cat ~/campusyamu/deploy/state/status.json            # the latest result
tail ~/campusyamu/deploy/state/history.log           # one line per run
cat ~/campusyamu/deploy/state/pending.json             # what is new on uat/all (from the last check)
journalctl -u campusyamu-deploy -n 200 --no-pager      # the full output of the runs (build output included)
journalctl -u campusyamu-deploy-request -n 200 --no-pager   # the same for runs started from the admin panel
systemctl list-timers campusyamu-deploy.timer          # when it runs next

sudo systemctl start campusyamu-deploy                 # deploy now (waits until it is done)
sudo systemctl stop campusyamu-deploy.timer            # pause the nightly deploy (until resumed or the VM restarts)
sudo systemctl disable --now campusyamu-deploy.timer   # pause it, and keep it paused after a restart
sudo systemctl enable --now campusyamu-deploy.timer    # resume
```

### When it is blocked

- **"the server is on branch …"**: someone checked out another branch on the server. Run `git checkout uat/all`.
- **"files changed on the server would be overwritten: …"**: a file in git was edited on the server, and the new commit changes the same file. Look at it with `git diff <file>`. Then either drop the server's change with `git checkout -- <file>`, or keep it with `git stash`. Run "Deploy now" afterwards.
- **"does not continue from the server's commit"**: `uat/all` was force-pushed or rebased. Make sure GitHub has the right version, then on the server run `git fetch && git reset --hard origin/uat/all && make docker-up`. This throws away changes to files that git tracks on the server, so check `git status` first.

## What the deploy does NOT do: do these by hand, before 23:00

- **Supabase migrations.** Run new files in `supabase/migrations/` in the Supabase SQL editor *before* the code that needs them goes live.
- **`.env`** on the server. New variables must be added by hand.
- **`config/settings.yaml`** on the server. It is not in git, and the server's copy stays on Gemini. When `config/settings.example.yaml` gets a new setting, add it to the server's copy by hand. Never copy a Mac's `settings.yaml` over it.
- **Caddy** (`/etc/caddy/Caddyfile`) and Langfuse.

## One-time setup

### On the server (after this has been merged into `uat/all`)

Don't `git pull` by hand first: that would move the code without rebuilding, and the old containers would keep running. Let the script do the first deploy itself, with its health check and rollback:

```bash
cd ~/campusyamu
git status                                     # should list no changed tracked files; see "When it is blocked" if it does
sudo -n true && echo "sudo ok"                 # the script needs sudo without a password (Azure's default)

git fetch origin uat/all
git show origin/uat/all:deploy/deploy.sh > /tmp/deploy.sh
bash /tmp/deploy.sh                            # the first deploy: takes a few minutes (rebuild)
cat deploy/state/status.json                 # expect "deployed"

sudo cp deploy/systemd/campusyamu-deploy.service deploy/systemd/campusyamu-deploy.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now campusyamu-deploy.timer
systemctl list-timers campusyamu-deploy.timer  # NEXT should be 23:00 Sri Lanka time (17:30 UTC)

sudo systemctl start campusyamu-deploy         # a run through systemd: expect "up_to_date"
cat deploy/state/status.json
```

Then turn on the watcher for the admin panel's buttons (also one time only):

```bash
cd ~/campusyamu
sudo cp deploy/systemd/campusyamu-deploy-request.path deploy/systemd/campusyamu-deploy-request.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now campusyamu-deploy-request.path
python3 deploy/check.py && cat deploy/state/pending.json   # what the Deploy card will show
```

If the unit files in `deploy/systemd/` change later, run the `cp` and `daemon-reload` lines again. Changes to `deploy.sh` itself need no setup; the next run uses them.

### On GitHub: protect `uat/all`

Go to Settings → Rules → Rulesets → New ruleset → New branch ruleset:

- Name: `uat/all`. Enforcement status: **Active**.
- Target branches: Add target → Include by pattern → `uat/all`.
- Turn on:
  - **Restrict deletions**
  - **Block force pushes**
  - **Require a pull request before merging**. Required approvals can stay 0 while there are two of you.
  - **Require status checks to pass**. Add **Python tests** and **Front-end build**. They appear in the list after the first pull request into `uat/all` has run them.

The checks are defined in [.github/workflows/tests.yml](../.github/workflows/tests.yml). They run on every pull request into `uat/all`, and you can also start them by hand from the Actions tab. They don't run on `dev/*` or `dev/all`. They use `config/settings.example.yaml` as the settings, and no secrets.
