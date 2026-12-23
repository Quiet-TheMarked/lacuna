# LACUNA

**Know what you're missing.**

LACUNA is a news publication with automated source acquisition, AI-assisted reporting and inspectable evidence. It supports editable reading preferences, source and topic filtering, saved articles, critical display exceptions and four persistent themes: Ink & Vermilion, Ivory, Minimal Graphite and Minimal Light.

Readers can opt into coarse manual locality ranking, inspect raw evidence and checked editorial perspectives, explore adjacent topics, and use Rapid Read with adjustable speed. Persistent accounts store communication profiles, custom monitoring feeds and feedback separately from the public publication. Free briefings select actual stored reporting and permitted public-source observations; they do not claim new AI synthesis or translation.

[Read the publication](https://news-platform-beta.viniguicoelho.chatgpt.site/).

## Run locally

Requires Docker. From this checkout:

```bash
docker build -t lacuna:local .
docker volume create lacuna-data
docker run -d --name lacuna-local --env-file production.env.example -e BIND_HOST=0.0.0.0 -e PORT=8080 -p 127.0.0.1:8882:8080 -v lacuna-data:/data lacuna:local
```

Open http://127.0.0.1:8882/ . A fresh installation starts empty and acquires its own evidence. Acquisition and accepted reporting take time; provider and source failures may delay articles. The named volume preserves articles, captures and monitoring state.

```bash
docker logs --tail 50 lacuna-local
docker stop lacuna-local
docker start lacuna-local
```

## Production and costs

`production.env.example` documents the controls. The default producer uses anonymous Pollinations Classic under its current service limits. The daily target is an operating objective, not measured throughput. No paid provider is enabled by default. Ollama and an explicitly configured OpenAI-compatible adapter are supported; paid operation requires credentials, authorization, token prices and a daily budget. Set `NEWS_PRIMARY_DESK=0` to disable automatic primary reporting while retaining acquisition and reading.

Simple reports use drafting and claim-level verification. Detailed commissions can use several writing operations. Numerical and citation checks supplement fallible model review. Article reading, themes and ordinary preferences reuse existing editions without inference. Acquisition, generation and synchronization need a running producer.

## Checks

Requires Python 3.12 or later; Node.js is used for JavaScript syntax checks.

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-beta.txt
python3 -m unittest discover -s tests -p 'test_news003.py'
python3 -m unittest discover -s tests -p 'test_release_beta.py'
python3 -m unittest discover -s tests -p 'test_lacuna003.py'
node --check assets/editorial-ui.js
```

The tests use isolated fixtures and temporary storage. They do not establish editorial accuracy or daily production capacity.

## Hosted publication

`public-site/worker/handler.js.txt` contains the hosted reader; `public-site/drizzle/` contains database migrations. Hosted snapshots keep published articles readable independently of the producer. Article pages include server-rendered text, citations, metadata, a sitemap and optional audience measurement.

For your own deployment, configure your Sites project ID in `public-site/.openai/hosting.json`, generate a local edition, run `python3 scripts/build-public-site.py`, and build using `public-site/scripts/build.sh`. The existing export requires at least seven approved articles. Hosting needs your own account, database binding and private `PUBLISH_TOKEN`. Optional synchronization reads ignored `.runtime/publication.json` containing `site_url` and `publish_token`; hosted personal monitoring also needs a backend relay. Operational status scripts currently target the original container name `news-platform-public-beta`; adapt that name for your installation. GitHub pushes do not deploy the publication.

## Boundaries and privacy

Coverage is selective. Automated evidence checks are distinguished from human editorial review and may miss errors. Accounts use password hashing, expiring server sessions and a one-time recovery code; email verification/delivery/recovery is not configured. Save the recovery code privately. Source monitoring and generated interpretation remain experimental. Critical display exceptions are separate from interruptive notifications, which are disabled.

Stripe hosted Checkout, customer portal, signed webhooks, account-bound entitlements, controlled premium tasks and private result caching are implemented. **Checkout and paid generation are unconfigured and unavailable in the current publication**, following the owner's decision. Signed synthetic contract checks are not real Stripe end-to-end transactions or revenue. FreeAI is also disabled pending a token and explicit data-handling/terms acknowledgement; private reader material is never routed to FreeAI. Paid APIs require a separately authorized budget and approved provider. See [activation and operating instructions](docs/INTELLIGENCE-OPERATIONS.md), [service settings](service.env.example), the [read-only public feed contract](docs/PUBLIC-FEED.md) and [optional remote-worker recipe](deploy/compose.remote.yml).

Reading preferences, saved articles and theme selections stay in the browser. Audience measurement is off by default, opt-in and respects Do Not Track. Production databases, reader objectives, source captures, prompt caches, publication tokens and API credentials are excluded from this repository.

## Attribution and licensing

See [image credits and reuse conditions](assets/ATTRIBUTION.md). Individual third-party assets retain their own terms. No additional software license is granted here. Access to a public source does not authorize unrestricted republication of its complete text. Production articles and retained evidence archives are not bundled.
