# Data separation

- `synthetic/`: generated 5,000-row purchase-order demo. Rebuild with `python -m src.generate_data`.
- `raw/`: future immutable, authorized source datasets (not yet acquired).
- `processed/`: future derived and validated data (not yet built).

All three directories are ignored by Git. The demo training script reads only
`data/synthetic/procurement_orders.csv`. Never place real procurement records there.
