# Week 3: AI Proposal / Document Application

This folder contains the Week 3 project brief and the reference assets for the build.

## Files

- `PRD.md`: the project brief
- `assets/intake-form-fields.md`: the intake fields from the proposal request form
- `assets/proposal-template.md`: the proposal structure students can adapt
- `assets/client-email-template.md`: the client email structure students can adapt

Start with `PRD.md`, then use the files in `assets/` as reference material for the application.

## The application

- `docs/decisions.md`: what is being built, and why
- `backend/`: FastAPI service and background worker
- `frontend/`: Next.js app. The browser only talks to this; it passes requests on to the backend

### Run it locally

You need Docker, [uv](https://docs.astral.sh/uv/) and Node 20.9 or later.

```bash
docker compose up -d
```

In `backend/`:

```bash
cp .env.example .env
uv run alembic upgrade head
uv run python -m app.seed
uv run uvicorn app.main:app --port 8000
```

In a second terminal, in `backend/`:

```bash
uv run python -m app.worker
```

In a third, in `frontend/`:

```bash
npm install
npm run dev
```

Open http://localhost:3000 and sign in as `sales@demo.example`. The password is `DEMO_PASSWORD` in `backend/.env`.

Drafts are simulated by default and labelled as such. To use Claude, set `SIMULATE_LLM=false` and
`ANTHROPIC_API_KEY` in `backend/.env`, then restart the backend and worker.

### Test it

```bash
docker compose exec db createdb -U postgres proposals_test
cd backend && uv run pytest
```

The tests wipe their database, and refuse to run on one whose name doesn't end in `_test`.

### Deploy to Fly.io

Both `fly.toml` files name the apps `koya-proposals-api` and `koya-proposals-web`. Names are shared by all Fly
users, so you may need to change them, including in `API_ORIGIN`.

1. Create both apps and a Managed Postgres cluster, then attach the cluster to the API app.
2. Give the API app a private address only: `fly ips allocate-v6 --private -a koya-proposals-api`.
3. Set `ANTHROPIC_API_KEY` and `DEMO_PASSWORD` with `fly secrets set`. Never commit them.
4. Run `fly deploy --no-public-ips` in `backend/`, then `fly deploy` in `frontend/`.
5. Create the demo accounts: `fly ssh console -a koya-proposals-api -C "python -m app.seed"`.

The worker and database run all the time and cost money. Fly has no spending cap, so set an alert and remove
the apps when the demo is over.
