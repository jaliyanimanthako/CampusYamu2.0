# Load test

Fake students doing what a real visit does (open the site, search **without AI**, open course pages, save the
list), stepped up until the site slows down. No chat, AI search or career research: nothing that costs money.

| File | What it is |
|---|---|
| `locustfile.py` | the fake students (Locust) |
| `steps.py` | the steps (10 → 20 → 40 ...) and the safety stop: more than 1% failed, or the slowest 5% over 5 s |
| `accounts.py` | test accounts `loadtest-01@example.com` ... for the live site: create, sign in, delete |

Local test copy: see the start of `locustfile.py` (tokens signed with `LOADTEST_JWT_SECRET`).

## Live check run sheet

**When:** late evening, done at least 30 minutes before the 23:00 deploy (it restarts the containers). Tell Chathura.

**1. Before (any time that evening)**

- Azure portal → the VM → Metrics → **CPU Credits Remaining**: write the number down. If it is low, the VM is
  already slowed down and the test would measure that instead.
- Create the test accounts (Mac, in the repo folder). Confirmed straight away, so Supabase sends no email:

  ```bash
  uv run --env-file .env.admin python scripts/loadtest/accounts.py create --count 30
  ```

**2. Watch the server (second terminal)**

```bash
ssh -i ~/.ssh/campusyamu-vm_key.pem azureuser@70.153.191.162
uptime
docker stats          # leave it running: CPU and memory of api, neo4j, web
```

**3. Sign the accounts in (right before the run; tokens last about an hour)**

```bash
uv run python scripts/loadtest/accounts.py tokens
```

**4. Run: 10 → 20 → 40 students, 2 minutes each (about 6 minutes)**

```bash
LOADTEST_TOKENS_FILE=~/.campusyamu-loadtest/tokens.json LOADTEST_STEPS=10,20,40 LOADTEST_STEP_SECONDS=120 \
LOADTEST_SPAWN_RATE=1 \
uvx --with pyjwt --from locust locust -f scripts/loadtest/locustfile.py,scripts/loadtest/steps.py \
  --host https://campusyamu.indonesiacentral.cloudapp.azure.com \
  --headless --only-summary --csv ~/.campusyamu-loadtest/live1 --csv-full-history
```

`LOADTEST_SPAWN_RATE=1` lets students arrive one a second, as real ones do (the default, 10 a second, sends a whole step at once: searches then queue behind each other).

Stop it yourself (Ctrl+C) if, in `docker stats`, neo4j memory goes over about 950 MB or anything looks wrong.

**Optional: 60 students for 2 minutes**, only if 40 looked healthy (no safety stop, the api's CPU in `docker stats`
under about 70%) and less than an hour has passed since step 3:

```bash
LOADTEST_TOKENS_FILE=~/.campusyamu-loadtest/tokens.json LOADTEST_STEPS=60 LOADTEST_STEP_SECONDS=120 \
LOADTEST_SPAWN_RATE=1 \
uvx --with pyjwt --from locust locust -f scripts/loadtest/locustfile.py,scripts/loadtest/steps.py \
  --host https://campusyamu.indonesiacentral.cloudapp.azure.com \
  --headless --only-summary --csv ~/.campusyamu-loadtest/live2 --csv-full-history
```

**5. Clean up straight after**

```bash
uv run --env-file .env.admin python scripts/loadtest/accounts.py delete     # "Deleted 30 test accounts; 0 left"
```

This also deletes their saved searches, lists and fingerprints. Then on the server:

```bash
cd ~/campusyamu
docker compose logs --since 30m api | grep -E '" 5[0-9][0-9] |Traceback|ERROR' | head -20
curl -s https://campusyamu.indonesiacentral.cloudapp.azure.com/v1/health
```

Check **CPU Credits Remaining** again, and that `/ctrl` → Users shows no `loadtest-` accounts.

**6. Results:** the Locust summary printed at the end, plus `~/.campusyamu-loadtest/live1_stats_history.csv`
(per second: students, requests, failures, speed). The CSV files hold no passwords or tokens.
