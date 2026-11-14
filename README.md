# HongShaoNiuRouMian

HongShaoNiuRouMian is an unsupervised log monitoring system that detects anomalous events by learning to predict the next log event's embeddings.

## Overview

Logs contain a lot of information, but their semistructured nature and poorly documented formats make large-scale analysis difficult. Systems that apply NLP techniques can also struggle with inflexible parsing rules, misinterpreted logs, high false-positive rates, and limited high-quality data.

Hongshaoniuroumian aims to address these problems. Some of its features include:

- **Unsupervised Learning:** Learns the patterns of an individual system from in-house data without requiring anomaly labels.
- **Fast Online Inference:** Designed to keep up with high-volume logging, reusing template embeddings to reduce computation during inference.
- **Semantic Interpretation:** Uses BERT embeddings to capture similarities in meaning between log templates.

Hongshaoniuroumian works in five stages:

1. **Parsing:** Drain3 is fitted to the dataset beforehand to separate log messages into event templates and variable parameters.
2. **Template Embedding:** BERT embeds the extracted templates after wildcards and irrelevant tokens are removed. During inference, unseen templates are matched to the most semantically similar known template.
3. **Parameter Embedding:** Timestamps are encoded using sine and cosine, numbers are encoded based on their deviation from the mean, and states are one-hot encoded.
4. **Prediction:** Two separate bidirectional LSTMs process the previous 100 events. Each branch uses attention pooling, and their representations are combined to predict the next embedding.
5. **Scoring:** Predicted and observed embeddings are compared using cosine similarity. Events with low similarity scores are flagged and reported.

On the Loghub 2.0 BGL dataset, Hongshaoniuroumian achieves 91% precision and 93% recall.

## Usage

The project uses [uv](https://docs.astral.sh/uv/) for Python and dependencies. From the repository root, install Python 3.12 and the locked dependencies into `.venv`:

```bash
uv sync
```

To train, set your input log and output paths in [`train.json`](train.json), then run:

```bash
uv run python src/hongshaoniuroumian/train.py --config train.json
```

To run inference, use your saved weights and matching Drain3 state:

```bash
uv run python src/hongshaoniuroumian/stream.py \
  --checkpoint data/bruh-best_model.pt \
  --miner-state data/bruh-templateminerstate \
  --output data/stream-results.jsonl < data/input.log
```

## Limitations

- Some parsing rules must be written manually; rules for OpenSSH 9.x/10.x are currently in place.
- Training data with few anomalies can be difficult to obtain, and contaminated datasets can substantially reduce accuracy.
- The way template and parameter representations are combined needs improvement, as the model tends to overfit to the parameter embeddings.

Though results based off cleaned and labelled datasets don't fully reflect performance on real-world systems, informal testing of hongshaoniuroumian on a live OpenSSH server caught many caught many brute-force attempts, key probes, and automated scans. My future plans with this project would probably focus on improving data preprocessing, which would give the model cleaner, more consistent inputs to learn from.
