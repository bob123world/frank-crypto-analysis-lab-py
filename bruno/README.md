# Bruno API collection

[Bruno](https://www.usebruno.com/) collection for exercising the **upstream/third-party
APIs this CLI consumes** (see `src/app/net.py`). Collections are plain-text `.bru` files,
committed to git — no Postman cloud, no opaque exports.

This is **not** part of `pytest`: unit tests stay hermetic (`fail_on_network_in_tests`),
so anything that touches the network lives here and runs separately.

## Layout

```
bruno/
  bruno.json            # collection manifest
  environments/         # per-env vars (base_url, user_agent)
    local.bru
    staging.bru
  health.bru            # sample liveness request
  fetch-example.bru     # mirrors net.py:fetch()
  .env.example          # required secret vars (copy to .env, gitignored)
```

## Run it

**Desktop app:** open Bruno → *Open Collection* → select this `bruno/` folder, pick an
environment (top-right), and send requests.

**CLI (headless / CI):**

```bash
# from the repo root
cp bruno/.env.example bruno/.env   # then fill in secrets
cd bruno && npx --yes @usebruno/cli run --env local
```

Or via the Makefile target:

```bash
make api-test        # runs the collection against the `local` environment
```

## Secrets

Put tokens in `bruno/.env` (gitignored) and reference them in requests as
`{{process.env.API_TOKEN}}`. `bru` and the desktop app auto-load `.env` from the
collection root. In CI they come from GitHub Actions secrets instead (see
`.github/workflows/bruno.yml`). Never hard-code secrets in `.bru` files.

## Environments

Edit `base_url` in `environments/local.bru` / `environments/staging.bru` to point at the
API you're integrating with. The `user_agent` var is sent on every request so Bruno
exercises the API with the same User-Agent the CLI uses.
