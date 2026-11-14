# `hongshaoniuroumian` package interface

This is the contract for code that uses the detector from outside the package: a training job, a stream processor, or an inference service. Treat the package as a black box. You give it a config file, and it either trains a model or loads one and scores log lines. Everything else inside the package, including parsing, Drain3, BERT embeddings and the BiLSTM, is internal and may change.

```python
import hongshaoniuroumian as hsn

hsn.fit("train.json")                    # train
model = hsn.load("train.json")           # load for serving
result = model.score(line)               # score one log line
```

## Input

The package reads **OpenSSH `sshd` syslog lines**, one event per line:

```
Aug 07 13:09:33 ip-172-31-8-104 sshd[942420]: Connection closed by 18.218.118.203 port 54288 [preauth]
```

The timestamp and PID become parameters, and the message goes to Drain3. A line that doesn't fit this shape is still accepted: the whole line is treated as the message and it gets no timestamp. Other log formats aren't supported.

## Installing

The package lives in the repository's uv workspace at `packages/hongshaoniuroumian`. Running `uv sync` at the repository root installs Python 3.12, the pinned dependencies and the package (editable) into the root `.venv`.

**From an app in this workspace** (such as `training/`, or later `streaming/` and `inference/`), declare the dependency in that app's `pyproject.toml`:

```toml
[project]
dependencies = ["hongshaoniuroumian"]

[tool.uv.sources]
hongshaoniuroumian = { workspace = true }
```

Then add the app's folder to `members` in the root `pyproject.toml`, if `packages/*` or an existing entry doesn't already cover it.

**From a project outside this repository**, add it as a path or git dependency:

```bash
uv add --editable /path/to/repo/packages/hongshaoniuroumian
uv add "hongshaoniuroumian @ git+<repo-url>#subdirectory=packages/hongshaoniuroumian"
```

The package contains no paths to data or model files. Each app supplies its own config file.

## The config file

One JSON file describes a model. `fit` reads it to train, and `load` reads the same file to serve, so the settings used at serving time always match the ones used in training.

```json
{
  "input_file": "data/ssh.log",
  "miner_state": "data/ssh-templateminerstate",
  "best_weights": "data/ssh-best_model.pt",
  "final_weights": "data/ssh-final_model.pt"
}
```

Relative paths are resolved against the folder that contains the config file, not the current working directory.

| Key | Required | Default | Meaning |
|---|---|---|---|
| `input_file` | yes | | Raw training log, one line per event. Only `fit` reads it. |
| `miner_state` | yes | | Drain3 template state. `fit` creates it if missing and reuses it otherwise. `load` requires it. |
| `best_weights` | yes | | Weights from the epoch with the lowest validation loss. |
| `final_weights` | yes | | Weights from the last epoch run. |
| `hidden_size` | no | `128` | LSTM hidden size. |
| `num_layers` | no | `2` | LSTM layers. |
| `dropout` | no | `0.2` | Dropout. |
| `epochs` | no | `10` | Maximum epochs. |
| `train_batch_size` | no | `32` | |
| `evaluation_batch_size` | no | `128` | |
| `learning_rate` | no | `3e-4` | AdamW learning rate, cosine-annealed to 1/100 of it. |
| `weight_decay` | no | `1e-2` | |
| `max_grad_norm` | no | `1.0` | Gradient clipping. |
| `early_stopping_patience` | no | `3` | Epochs without improvement before stopping. |
| `min_validation_improvement` | no | `1e-4` | Smallest drop in validation loss that counts as an improvement. |
| `parameter_loss_weight` | no | `0.25` | Weight of the parameter loss relative to the template loss. |
| `seed` | no | `42` | Seed for the random split and model initialization. |

An unknown key raises `ValueError`, so a misspelled setting can't be silently ignored.

**Do not change `hidden_size`, `num_layers` or `dropout` after training.** `load` builds the model from these values, so they must describe the saved weights. To try different values, copy the config and give the copy its own output paths.

The window length is fixed at 100 events. It is not a config setting.

## Training: `fit`

```python
result = hsn.fit("train.json", progress=True)
```

- **Accepts:** a path to a config file, or a `TrainConfig` object (`hsn.TrainConfig.from_json(path)`, or build one directly).
- **Writes:** `miner_state` (if it doesn't exist yet), `best_weights` and `final_weights`. Parent folders are created as needed.
- **Returns:** a `TrainResult`:

  | Field | Type | |
  |---|---|---|
  | `train_losses` | `list[float]` | Mean training loss per epoch |
  | `validation_losses` | `list[float]` | Validation loss per epoch |
  | `best_validation_loss` | `float` | |
  | `test_loss` | `float` | Test loss using `best_weights` |
  | `stopped_early` | `bool` | |
  | `epochs_run` | `int` | |

- **Output:** `progress=False` turns off the progress bar. Per-epoch losses are still printed.
- **Reproducible in practice:** training is seeded, and repeated runs with the same config and data have produced byte-identical weights on the same machine. GPU kernels don't guarantee this, so don't depend on it.
- **Raises:** `FileNotFoundError` if `input_file` does not exist.

## Serving: `load` and `AnomalyModel`

```python
model = hsn.load("train.json", weights="best")   # or weights="final"
```

`load` returns an `AnomalyModel`. Loading is slow, because it starts BERT and embeds every template, so load once per process and reuse the model.

If you have the weight and Drain3 files but no config file, as in a deployment that only ships those artifacts, load from the files directly:

```python
model = hsn.AnomalyModel.from_files(
    "models/ssh-final_model.pt",
    "models/ssh-templateminerstate",
    hidden_size=128, num_layers=2, dropout=0.2,   # must match training
    device=None,                                  # default: CUDA if available
)
```

A missing weights or Drain3 file raises `FileNotFoundError`.

### Two ways to score

| | `model.score(line)` | `model.score_window(history, line)` |
|---|---|---|
| Window | Kept inside the model: the last 100 lines it was given | Supplied by the caller on every call |
| State | Stateful: each call adds the line to the window | Stateless: nothing is remembered |
| Use for | One ordered stream in one process | Services, where any worker may get any request |
| Warm-up | The first 100 lines return `scored: false` | Any call with fewer than 100 history lines returns `scored: false` |
| Cost per call | One prediction | Parses all history lines again, then one prediction |

- **One stream per window:** with `score`, a model holds the window for one stream. For several hosts, keep one model per host, or call `model.reset()` when switching. A window that mixes hosts gives meaningless scores.
- **History length:** with `score_window`, `history` is the raw log lines in order, oldest first. Only the last 100 are used, so passing more is harmless.

Both methods return the same JSON-serializable dict:

| Key | Type | Meaning |
|---|---|---|
| `scored` | `bool` | `false` during warm-up. The similarities are then `1.0` and mean nothing. |
| `template_similarity` | `float` | Cosine similarity between the predicted and actual template embedding. **Lower means more anomalous.** |
| `parameter_similarity` | `float` | Same for the parameter (timestamp) embedding. |
| `template_id` | `int` | Drain3 template the line matched. |
| `template` | `str` | That template's text. |
| `matched_by_similarity` | `bool`, optional | Present when the line matched no known template exactly and was assigned the closest one by embedding similarity. Such lines are often worth a look on their own. |
| `matched_template_similarity` | `float`, optional | How close that closest template was. |

The package doesn't classify lines. Deciding which scores count as anomalies, for example with a `template_similarity` threshold, is up to the caller.

### Other members

- `model.window_size`: always `100`.
- `model.templates`: `dict[int, str]` of every known template by ID.
- `model.reset()`: empties the window used by `score`.

### Errors

| Exception | When |
|---|---|
| `hsn.LogParseError` (subclass of `ValueError`) | A line could not be parsed or matched to a template. With `score`, the line is not added to the window. |
| `FileNotFoundError` | A file named in the config, or given to `from_files`, is missing. |
| `ValueError` | Unknown config key, or `weights` other than `"best"`/`"final"`. |

## Split deployment: `Featurizer`, `Window`, `Predictor`

`AnomalyModel` is three parts joined together. ARCHITECTURE.md runs them in different processes: the stream worker featurizes and keeps per-host windows, and the inference service only predicts. Use the parts directly for that.

```python
import hongshaoniuroumian as hsn

# Stream worker: needs the Drain3 state and BERT.
featurizer = hsn.Featurizer.from_miner_state("data/ssh-templateminerstate")
windows: dict[str, hsn.Window] = {}               # one per host

event = featurizer.featurize(line)                 # hsn.Event
window = windows.setdefault(host, hsn.Window())
if window.full:
    ...  # send window.templates, window.parameters, event.template_vector, event.parameter_vector
window.append(event.template_vector, event.parameter_vector)

# Inference service: needs only torch and the weights.
predictor = hsn.Predictor.from_weights(
    "data/ssh-best_model.pt",
    template_dim=768,                              # featurizer.template_dim
    hidden_size=128, num_layers=2, dropout=0.2,    # must match training
)
template_similarity, parameter_similarity = predictor.score(
    template_window, parameter_window, template_vector, parameter_vector
)
```

| Part | Holds | Loads | State |
|---|---|---|---|
| `Featurizer` | Drain3 templates and their BERT vectors | Drain3 state, BERT | none: `featurize(line)` gives the same result every time |
| `Window` | The last `hsn.WINDOW_SIZE` (100) event vectors | nothing | one per stream |
| `Predictor` | The BiLSTM | the weights; imports **only torch** | none: `score(...)` gives the same result every time |

- **`Event` fields:** `template_id`, `template`, `template_vector` (a 768-value tensor), `parameter_vector` (10 values), `matched_by_similarity` and `matched_template_similarity`.
- **Predictor only:** `import hongshaoniuroumian.predictor` doesn't load transformers or Drain3, so an inference image needs only torch and the package.
- **Same scores:** featurize → `Window` → `Predictor.score` gives exactly the scores of `AnomalyModel.score`.
- **Sending windows over the network:** every `template_vector` is one of `featurizer.template_vectors[template_id]`, including for lines matched by similarity. A service holding that table could receive template IDs instead of vectors. This isn't built yet.

## Outside the interface

Everything not listed above is internal and may change without notice. That includes `features.parsing`, `features.templates`, `features.encoders`, `predictor.model` and everything in `training`.
