"""Train a model: uv run training/train.py [config.json]  (default: training/train.json)."""

import sys
from pathlib import Path

import hongshaoniuroumian as hsn

config = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("train.json")
result = hsn.fit(config)
print(f"best validation loss {result.best_validation_loss:.4f}, test loss {result.test_loss:.4f}")
