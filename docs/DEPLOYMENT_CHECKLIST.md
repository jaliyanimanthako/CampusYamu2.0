# Pre-Deployment Checklist

Complete these checks before deploying **CampusYamu** to a public or production server.

---

## 1. Secrets & Environment Variables (`.env`)

- [ ] **Verify `.env` and `config/settings.yaml` are untracked** — neither file should be committed to Git.
- [ ] **Set production API keys**:
  - `OPENAI_API_KEY`
  - `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`
  - `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` (if tracing is enabled)
- [ ] **Set a strong `ADMIN_TOKEN`** (minimum 32 random characters, e.g. `openssl rand -hex 32`) if token-based admin CLI/API access is needed.
- [ ] **Remove `CAMPUSYAMU_ADMIN_PROXY_INJECT_TOKEN: "1"`** from `docker-compose.yml` (or override to `"0"` in production) so `campusyamu.web` never auto-injects `ADMIN_TOKEN` on behalf of incoming requests.

---

## 2. Authentication & Admin Access (`/ctrl`)

- [ ] **Enable Supabase Auth** by setting `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` (plus `SUPABASE_JWT_SECRET` / JWKS access if required).
- [ ] **Assign admin role in Supabase** — only accounts with `app_metadata.role = "admin"` should be able to access `/ctrl` and `/admin/v1/*`.
- [ ] **Confirm `/ctrl` login flow** — verify unauthenticated requests to `/admin/v1/*` return `401` and non-admin Supabase users receive `403`.
- [ ] **Restrict `/admin/v1/*` & `admin-api` (`:8790`)** — do not expose port `8790` publicly; keep it bound to `127.0.0.1` or behind a VPN / private network.

---

## 3. CORS & Reverse Proxy / HTTPS

- [ ] **Set explicit `API_CORS_ORIGINS`** in `.env` (e.g. `https://campusyamu.lk`) so the Student API (`:8780`) only accepts requests from your production frontend domain.
- [ ] **Keep `ADMIN_API_CORS_ORIGINS` empty (`[]`)** unless the Admin API is intentionally called from a separate origin.
- [ ] **Terminate TLS (HTTPS)** in front of `web` (`:8770`) and `api` (`:8780`) using Nginx, Caddy, or a cloud load balancer.
- [ ] **Set `CAMPUSYAMU_API_BASE_URL`** for `web` to your public HTTPS API URL (e.g. `https://api.campusyamu.lk` or proxied `/v1` path) so `/config.js` points browsers to the right endpoint.
- [ ] **Enable reverse-proxy rate limiting** on auth, chat, recommendation, and `/admin/v1/books` upload endpoints.

---

## 4. Docker & Host Permissions

- [ ] **Rebuild the Docker image** after code or frontend changes:
  ```bash
  docker compose up -d --build
  ```
- [ ] **Check mounted volume permissions** — `docker/Dockerfile` runs as the non-root `app` user. Ensure host `./data` and `./outputs` directories are readable/writable by the container user.
- [ ] **Review port bindings in `docker-compose.yml`** — by default `api` (`8780`), `web` (`8770`), and `admin-api` (`8790`) are bound to `127.0.0.1`. Keep them bound to `127.0.0.1` when a reverse proxy runs on the same host.

---

## 5. Data & Runtime Verification

- [ ] **Build and type-check the frontend**:
  ```bash
  cd frontend && npm run typecheck && npm run build
  ```
- [ ] **Verify health endpoints after startup**:
  - Student API: `GET /v1/health`
  - Admin API: `GET /admin/v1/health`
  - Web config: `GET /config.js`
- [ ] **Smoke-test core user flows**:
  - Sign up / sign in (Google OAuth or email)
  - Course search, recommendations, and course chat
  - Admin dashboard at `/ctrl` (verify auth gate, live edition status, and usage view)

---

## Payments (PayHere)

Before turning on **live** payments (`PAYHERE_MODE=live`):

- [ ] **Sandbox first:** run the whole flow on sandbox.payhere.lk with its own merchant id and secret:
  checkout → the plan unlocks → a renewal (the sandbox charges one about a minute after the first payment) → cancel.
  `GET /admin/v1/billing/events` shows every notification and what was done with it.
- [ ] **Legal pages published** on the site: Terms of Service, Privacy Policy, Refund and Cancellation Policy (drafts in
  `docs/legal/`, approved by the owner or a legal adviser). PayHere checks them before approving the merchant.
- [ ] **Domain approved** in PayHere (Settings → Domains & Credentials) and the **live merchant secret** for it in `.env`
  (`PAYHERE_MERCHANT_ID`, `PAYHERE_MERCHANT_SECRET`). Never in the frontend, never in git.
- [ ] **`CAMPUSYAMU_PUBLIC_API_URL` is the public https address** of the student API: PayHere posts payment results to
  `/v1/billing/payhere/notify` there. **`CAMPUSYAMU_APP_URL`** is the app (where students come back).
- [ ] **Cancelling from the app:** a PayHere app with Subscription Manager access (`PAYHERE_APP_ID`, `PAYHERE_APP_SECRET`),
  and the server's IP allow-listed by PayHere (email support@payhere.lk). Without it, cancel in the PayHere dashboard.
- [ ] **Rate limits** at the reverse proxy on `/v1/billing/checkout` and `/v1/billing/payhere/notify` (the app itself
  allows 5 unfinished checkouts per student per hour, and refuses notifications whose signature doesn't match).
- [ ] **Plans priced:** `price_lkr` and `billing_interval` set on each paid plan (admin panel → Plans).
- [ ] **`GET /admin/v1/setup`** → `payments.problems` is empty.
- [ ] Refunds are made in the PayHere dashboard, then recorded in the admin panel (Billing → invoice → Refund).

