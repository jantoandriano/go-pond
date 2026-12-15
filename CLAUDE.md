# go-pond

Portfolio project: fish pond monitoring with Claude. Read `docs/ROADMAP.md` for the plan and
the reasons behind it. Work on one milestone at a time.

## Rules
- Fixed rules detect problems. Claude explains and suggests; it never triggers alerts or
  controls a device directly.
- Non-urgent device actions need a person's approval. Limits are checked in code.
- Never invent alert thresholds or feeding rates. Each needs a cited aquaculture source.
- Label every reading's `source`. Never present synthetic data as real.
- A missing sensor value is null, never 0.
- The photo check is a first screening, not a diagnosis. Always say so to the user.
- The app must still run, and basic alerts must still go out, when Claude is unavailable.
- Secrets live in `.env` only. Never commit or print them.

## Commands
- Run everything: `docker compose up --build`
- Backend (in `backend/`): `pytest`, `ruff check --config pyproject.toml . ../simulator`
- New migration (in `backend/`): `alembic revision --autogenerate -m "message"`
- Frontend (in `frontend/`): `npm run typecheck`, `npm run build`
