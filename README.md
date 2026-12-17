# gateway-pilot

Public stand-in for a team service repository, used to trial [review-gateway](https://github.com/Y1I1/review-gateway).

The app is **Harbor Catalog**: a fictional FastAPI product and order API with made-up SKUs and
customers. It contains no real company names, customer data, or internal URLs.

```sh
uv sync --extra dev
uv run uvicorn harbor.api.app:app --reload
uv run pytest
```

Gateway install: vendored at `.github/gateway/` (option b in `review-gateway`’s `docs/DEPLOY.md`).
