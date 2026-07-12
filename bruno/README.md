# Bruno API collection

[Bruno](https://www.usebruno.com/) collection for exercising the **Kraken public API**
this CLI consumes (see `src/app/kraken.py`). Collections are plain-text `.bru` files,
committed to git — no Postman cloud, no opaque exports.

This is **not** part of `pytest`: unit tests stay hermetic (`fail_on_network_in_tests`),
so anything that touches the real API lives here and runs separately.

## Layout

```
bruno/
  bruno.json            # collection manifest
  environments/         # per-env vars (base_url, user_agent, default pair/interval)
    local.bru
    staging.bru
  health.bru            # /0/public/Time       — mirrors kraken.get_server_time()
  ohlc.bru              # /0/public/OHLC       — mirrors kraken.get_ohlc()
  trades.bru            # /0/public/Trades     — mirrors kraken.get_trades()
  asset-pairs.bru       # /0/public/AssetPairs — mirrors kraken.list_asset_pairs()
  .env.example          # optional secret vars (copy to .env, gitignored)
```

## Run it

**Desktop app:** open Bruno → *Open Collection* → select this `bruno/` folder, pick an
environment (top-right), and send requests.

**CLI (headless / CI):**

```bash
cd bruno && npx --yes @usebruno/cli run --env local
```

Or via the Makefile target:

```bash
make api-test        # runs the collection against the `local` environment
```

## Environments

Both environments point at `https://api.kraken.com` — the public market-data API has no
staging tier. Change `pair`/`interval` in `environments/*.bru` to exercise other markets.
The `user_agent` var matches the CLI's `APP_USER_AGENT` so Bruno hits the API exactly the
way the app does.

## Secrets

Only public endpoints are used today, so no secrets are required. If private (signed)
endpoints are ever added, put keys in `bruno/.env` (gitignored) and reference them as
`{{process.env.KRAKEN_API_KEY}}` — never hard-code them in `.bru` files.
