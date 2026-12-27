# acme-billing

Small internal service that turns usage events into monthly invoices.

## Local setup

1. Create a virtualenv and run `pip install -r requirements.txt`.
2. Put your credentials in `.env` (never commit it).
3. Run `python -m src.billing --dry-run` to check that everything loads.

## Tests

Run `pytest -q`.
