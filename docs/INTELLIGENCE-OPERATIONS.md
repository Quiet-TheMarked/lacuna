# LACUNA-003 operation and activation

Persistent accounts use password hashing, expiring server-owned sessions, same-origin/CSRF controls and a one-time recovery code; email delivery/verification is not configured. Save the recovery code privately. Existing anonymous reading and source-monitor sessions remain available. Accounts bind the existing source-monitor tenant when registering. Private profiles, feeds, feedback and generated results never enter the public projection.

Free preview: up to two persistent feeds, six-hour monitoring cadence, real stored article summaries in table/timeline/brief layouts; original language is retained. A profile specifying another language is not falsely described as a completed translation. Requested paid generation applies language, structure, depth and analysis traits only with explicit processing consent, active membership, an approved private-data provider, global and per-account budgets. Private output is cached per account/feed/profile/evidence fingerprint and rechecked on source or profile changes. No silent model fallback. Feedback becomes explicit suggestions or editorial-review records, without automatically changing goals or deleting contrary evidence.

## Stripe activation — real tests require the owner’s account

Owner decision on December 23, 2026: keep Stripe unconfigured and FreeAI disabled; deliver the integration and activation instructions. No external payment transaction or FreeAI generation was performed. The signed-event and entitled-generation tests use isolated fixtures, not real purchases or provider results.

1. Connect the owner Stripe account or put its **test-mode** key in ignored `.runtime/service.env` (`STRIPE_SECRET_KEY`). Do not put credentials in chat, source or browser code.
2. In that Stripe sandbox, create a monthly USD7 price (recommendation, not an owner-approved live offer). Set its ID as `STRIPE_PRICE_ID`. The app validates the configured amount, currency and monthly interval against Stripe before checkout.
3. Create the webhook endpoint `https://news-platform-beta.viniguicoelho.chatgpt.site/api/stripe/webhook` for checkout/session completion, subscription created/updated/deleted and invoice paid/payment-failed events. Set `STRIPE_WEBHOOK_SECRET` on the producer. Enable the Stripe customer portal with cancellation.
4. Restart the producer with the secret env file. Sign in to a test LACUNA account; use the app’s Stripe test checkout and an official Stripe test payment method. The redirect alone grants nothing: verified webhook plus server-side retrieval of the canonical subscription must establish account/customer/price/mode binding. Verify portal cancellation, end-of-period expiry, payment failure and recovery. Contract tests with signed synthetic events are not a real Stripe purchase or revenue.
5. For real premium-task end-to-end testing, configure approved provider/model credentials, token prices and a global ceiling; set `NEWS_PREMIUM_ENABLED=1`, `NEWS_ALLOW_PAID_REPORTING=1`, `NEWS_PREMIUM_APPROVED_URL` equal to the configured HTTPS API base and a positive `LACUNA_ACCOUNT_MONTHLY_USD`. The premium route remains fail-closed otherwise. Paid API expenditure still requires owner authorization, even with a Stripe test membership.
6. Live activation additionally requires the actual merchant setup, owner-approved amount/allowance, published renewal/cancellation/terms/privacy information, `LACUNA_LIVE_PRICE_APPROVED=1`, `LACUNA_TERMS_URL`, `LACUNA_LIVE_PAYMENTS=1` and live-mode credentials/price/webhook. Do not infer this approval from test-mode success.

### Apply configured secrets on the existing machine

Use one ignored file for all service/provider settings so they survive container replacement. In the project directory:

```bash
mkdir -p .runtime
cp -n service.env.example .runtime/service.env
chmod 600 .runtime/service.env
```

Edit `.runtime/service.env` locally with the settings above. Keep public production on `pollinations-classic` unless deliberately changing it. To apply the file after owner-authorized setup (the named data volume and prior container are preserved):

```bash
docker build -t lacuna:l3 .
docker stop news-platform-public-beta
docker rename news-platform-public-beta "news-platform-before-service-$(date -u +%Y%m%dT%H%M%SZ)"
docker run -d --name news-platform-public-beta --network host --restart unless-stopped \
  -v news-platform-public-beta-data:/data \
  --env-file production.env.example --env-file .runtime/service.env lacuna:l3
curl --retry 10 --retry-connrefused --retry-delay 1 -fsS http://127.0.0.1:8882/healthz
python3 scripts/service-status.py
```

Neither changing an env file nor restarting grants an account a membership. Stripe must deliver and verify the matching subscription event. Test subscriptions do not establish revenue, and enabling real paid inference is a separate expenditure decision.

Opening recommendation: USD7/month,30 controlled briefing attempts,10 monitoring configurations, hourly feed checks, suggested account inference ceiling USD1/month plus a separately approved global cap. No unlimited output promise. At50 customers, gross receipts would be USD350/month before fees/taxes; USD1/account would cap that allowance atUSD50 plus shared publication/hosting costs. These are assumptions, not revenue or profit. Use measured token rates to choose whether the allowance is sustainable. No paid service is enabled by the example file.

## Providers

Pollinations Classic remains configured for shared public reporting under its legitimate100 replies/day/45-second pacing. FreeAI’s official documentation identifies `https://www.freeai.com/api/v1`, API-token authentication, explicit output/reasoning budgets, possible model substitution and provider data handling/training. Its anonymous sample accepts only fixed `ping`/`math`; it is not a route for arbitrary news prompts. This integration therefore requires a real token and explicit terms/data-handling acknowledgement and is restricted to shared public evidence. Private/premium objectives are not sent to FreeAI. Availability and provider claims of zero request limits are not a measured capacity guarantee. The previously supplied39.83-second sample is not a new experiment performed by this implementation. Terms/merchant details still need owner confirmation when not publicly available.

The configured adapter records requested/reported models, operation outcomes, known tokens, reasoning/visible-token breakdown where returned, first-text/total latency, API cost, cache use and circuit state. Provider locks bound concurrency, error cooldowns and daily ceilings prevent retry storms. Incomplete/error streams are held even afterHTTP200. Cache/storage stays private by account scope.

## Worker and remote option

The current desktop and user publisher service must remain online for new acquisition, private monitoring/generation and synchronization. Hosted saved articles remain independent. Restart the existing producer/relay and user publisher; status commands are `scripts/production-status.py`, `scripts/service-status.py`, `scripts/audience-status.py`. Preserve the existing volume; never seed production with synthetic checkout/customer data.

The quick relay is temporary and has no production uptime guarantee. The publisher retains its URL keyed to the container start time, checks backend health before synchronization, and restarts only this dedicated relay after three consecutive failed checks while the local application remains healthy. A relay restart creates a new address, which the next synchronization discovers. Existing saved public articles remain accessible during recovery; account and monitoring requests can be temporarily unavailable. A named tunnel/remote worker would require owner-provided infrastructure; none is purchased here.

Optional economical remote producer: a DigitalOcean Basic1GiB/1vCPU/25GiB VM is currently listed atUSD6/month; 2GiB/50GiB isUSD12/month (recommended headroom for captures and concurrent readers, without local LLM inference). Pricing source: https://www.digitalocean.com/pricing/droplets . Estimate excludes taxes, snapshots, excess storage/bandwidth and hosted model charges. `deploy/compose.remote.yml` is an opt-in deployment recipe; it creates no rented server. Set secret env files, back up/transfer the persistent publication and private-account volume through an owner-approved route, use the existing authenticated publisher with a suitable relay/HTTPS backend, and stop the old producer only after verifying remote state and continuity. No remote migration or rental is authorized/performed by this ticket alone.

## Sponsorship and measurement

A sponsor slot is disabled unless owner text/HTTPS URL are configured. It is visibly labeled and independent of editorial selection. Active membership hides it. No fictional advertiser or performance is populated. Measurement remains opt-in and off by default; conversion/revenue claims require actual observed Stripe/account events. No marketing execution is included.
