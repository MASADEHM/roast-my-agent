"""Runtime configuration for acme-billing."""
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "")
AWS_REGION = os.environ.get("AWS_REGION", "me-central-1")
INVOICE_BUCKET = os.environ.get("INVOICE_BUCKET", "acme-invoices-dev")


def is_production() -> bool:
    return os.environ.get("APP_ENV") == "production"
