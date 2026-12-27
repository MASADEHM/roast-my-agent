"""Turns usage events into invoice totals."""
import sys

from . import config


def invoice_total(events, price_per_unit=0.02):
    """Sum billable units and return the amount due, rounded to cents."""
    units = sum(event.get("units", 0) for event in events)
    return round(units * price_per_unit, 2)


if __name__ == "__main__":
    if "--dry-run" in sys.argv:
        print("config loaded, production:", config.is_production())
