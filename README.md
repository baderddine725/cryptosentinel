# CryptoSentinel

Real-time crypto risk monitoring on AWS: live prices and news flow through Kafka,
SageMaker models flag abnormal moves and forecast volatility, and an LLM agent
explains each shock with cited news.

**Milestone 1 (this version):** project skeleton, laptop/AWS switch, ingestion
(Binance + news into Kafka), the data lake (raw zone + 12-month history) and the
shared feature code, with 16 unit tests. **Prototype:** `sentinel-lite` runs the whole alert
chain (22 tests in total), deployable on AWS as one CloudFormation stack.

```
Binance WebSocket ─► price_producer ─► prices.trades / prices.klines ─┐
RSS + CryptoPanic ─► news_producer  ─► news.raw ──────────────────────┼─► Kafka ─► lake_sink ─► data lake (raw/)
Binance history files ─► download_history ────────────────────────────────────────────────► data lake (raw/history/)
                                                     processing/features.py  (shared by training and live)
```

## Laptop vs AWS: only `.env` changes

| | Laptop (`.env.local.example`) | EC2 (`.env.aws.example`) |
| --- | --- | --- |
| Kafka, producers, sink | Docker Compose | the same Docker Compose |
| Data lake | folder `./data/lake` (`STORAGE=local`) | S3 bucket (`STORAGE=s3`) |
| DynamoDB | DynamoDB Local container | Amazon DynamoDB |
| Notifications | printed in logs (`NOTIFY=log`) | Amazon SNS e-mail |

Lake keys are identical in both modes (`raw/prices.klines/dt=…/hour=…/…json`), so code never changes.

## Run it on your laptop (Windows: inside WSL2 Ubuntu)

Prerequisites: Docker Engine + Compose plugin, `make`, Git. On Windows, run everything
inside WSL2 so `network_mode: host` behaves like on EC2.

```bash
make env            # 1. creates .env from .env.local.example (edit it to add a CryptoPanic key, optional)
make up             # 2. builds the image, starts Kafka, DynamoDB Local, producers, sink
make topics         # 3. creates the 6 Kafka topics
make init           # 4. creates the DynamoDB tables and the lake folder
make test-binance   # 5. feasibility check: prints 5 BTC trades
make test           # 6. unit tests: expect "16 passed"
```

Then watch it work:

```bash
make logs           # "minute closed …" every minute, "poll_rss: N new items", "wrote N rows -> …"
make peek           # 3 messages from each topic
ls -R data/lake/raw | head    # one new file per topic every minute
```

## Download the training history (12 months, 10 coins)

```bash
make history        # ~120 CSV files, a few hundred MB, 10-20 min; safe to stop and resume
docker compose run --rm --no-deps lake-sink python tools/feature_preview.py BTCUSDT 2026-10
```

The preview prints the 5 most unusual minutes of that month with their features:
a first look at what the anomaly model will learn from.

## Milestone 1 checklist

- [ ] `make test-binance` prints trades
- [ ] `make test` → 16 passed
- [ ] `make peek` shows trades, closed candles (10 per minute) and news with `coins` tagged
- [ ] `data/lake/raw/prices.klines/…` gets a new file every minute
- [ ] `make history` finished; `feature_preview.py` prints a table

## Layout

```
common/        config.py (settings), storage.py (lake: folder or S3)
producers/     price_producer.py, news_producer.py
processing/    lake_sink.py, features.py, glue_klines.py (Glue ETL: raw JSON -> Parquet)
prototype/     sentinel_lite.py (end-to-end alert chain)
history/       download_history.py
infra/         cloudformation/ (the stack + deploy.sh), create_topics.sh, check_binance.py
               (bootstrap_aws.sh, start_session.sh, status.sh, teardown.sh: old Learner Lab scripts)
tools/         feature_preview.py
tests/         unit tests (pytest)
```

## Run the prototype (sentinel-lite)

The whole chain, end to end: closed candles + news → features → rule detector (stand-in for
the SageMaker model) → LLM explanation → rule-based risk level → alert (logs / SNS e-mail) +
JSON record in `alerts/dt=…/`. The LLM is chosen in `.env`: `LLM_PROVIDER=bedrock` (Nova Lite,
no key, on AWS), `groq` (needs `LLM_API_KEY`) or `none` (rule-based explanations).

```bash
docker compose logs -f sentinel-lite      # "minute … biggest move …" every minute
# one full alert right away (forced on BTC, marked [TEST]):
docker compose run --rm sentinel-lite python prototype/sentinel_lite.py --test-alert BTCUSDT
```

## Deploy on AWS (standard account, one CloudFormation stack)

`infra/cloudformation/cryptosentinel.yaml` creates everything: S3 lake (kept on delete),
DynamoDB tables, SNS topic, IAM roles, EC2 instance (Docker + this repo + `.env` wired to the
stack, daily auto-stop), Glue ETL job + crawler, Athena workgroup, CloudWatch dashboard, and the
SageMaker serverless endpoints once models are trained. `deploy.sh` also adds a $50 budget alert.

```bash
aws login                                             # once per 12 h (browser)
bash infra/cloudformation/deploy.sh up                # asks for your IP and e-mail (~10 min)
bash infra/cloudformation/deploy.sh status            # links: shell, dashboard, CloudWatch
bash infra/cloudformation/deploy.sh stop | start      # stopped = no compute cost
bash infra/cloudformation/deploy.sh down              # delete all but the data lake
```

Web app: `http://<Elastic IP>:8501` (public and read-only by default, `PublicDashboard=false` limits
it to your IP). `web/` = a FastAPI JSON API (`web/data.py` reads the DynamoDB serving layer
`cs-live` / `cs-alerts` / `cs-news` and the model reports in S3, cached ~1 min for all visitors)
and a front end in plain HTML/CSS/JS + Plotly.js (`web/static/`): Overview (risk regime, market
stress), Market intelligence, Risk monitoring (alert timeline), News intelligence, Model
observability, System health. Run it locally: `uvicorn web.server:app --port 8501`.

Train and serve the models (the Free plan has no SageMaker training quota, so training runs on
the instance and SageMaker serves):

```bash
docker compose run --rm --no-deps lake-sink python history/download_history.py --months 12   # once
docker compose run --rm trainer python ml/train.py       # ~3 min, prints the serve command
bash infra/cloudformation/deploy.sh serve s3://…/xgb/model.tar.gz s3://…/anomaly/model.tar.gz   # laptop
```

Shell on the instance: EC2 console → `cs-app` → Connect → Session Manager (no SSH key).
First-boot log: `sudo tail /var/log/cs-bootstrap.log` (last line `BOOTSTRAP DONE`).
Console-only step: confirm the SNS e-mail. The repository must stay public: the instance clones it.

## Notes

- Use `make down` (stop), not `docker compose down`: `down` deletes the Kafka container and its topics.
- CryptoPanic's response fields have changed between API versions: run
  `curl "$CRYPTOPANIC_URL?auth_token=$CRYPTOPANIC_KEY&public=true" | head -c 1500` once and adjust
  `from_cryptopanic()` if needed (marked `CHECK`). Without a key, RSS feeds still work.
