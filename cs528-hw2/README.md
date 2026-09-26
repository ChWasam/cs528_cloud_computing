# CS528 HW2

Reads a 12K-page HTML dataset from Google Cloud Storage, computes link stats,
PageRank, and closeness centrality.

## Setup

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
uv sync
```

## Run

```bash
uv run cs528-hw2
```

## Test

```bash
uv run pytest tests/ -v
```
