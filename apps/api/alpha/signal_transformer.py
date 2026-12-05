"""Compact temporal attention over numerical stock-research tokens."""

from dataclasses import dataclass

import numpy as np


POLICY = "temporal-attention-v1"
WIDTH = 16
EPOCHS = 8
BATCH_SIZE = 256
LEARNING_RATE = 0.008
WEIGHT_DECAY = 0.01
ATTENTION_SCALE = WIDTH ** -0.5


def softmax(scores):
    exponent = np.exp(scores - scores.max(axis=-1, keepdims=True))
    return exponent / exponent.sum(axis=-1, keepdims=True)


def standardize(tokens, center, scale):
    valid = np.isfinite(tokens)
    scaled = (np.where(valid, tokens, center) - center) / scale
    return np.concatenate((np.clip(scaled, -5, 5), ~valid), axis=-1)


@dataclass(frozen=True)
class TemporalAttention:
    center: np.ndarray
    scale: np.ndarray
    weights: dict[str, np.ndarray]

    @property
    def parameter_count(self):
        return sum(weight.size for weight in self.weights.values())

    def save(self, path):
        with open(path, "wb") as file:
            np.savez_compressed(file, policy=POLICY, center=self.center, scale=self.scale, **self.weights)

    def predict_proba(self, tokens):
        tokens = np.asarray(tokens, dtype=np.float32)
        if tokens.ndim != 3 or tokens.shape[1:] != (
            len(self.weights["position"]), len(self.center)
        ):
            raise ValueError("Tokens must match the fitted attention model")
        if len(tokens) == 0:
            return np.empty((0, 3), dtype=np.float32)
        probs, _ = forward(standardize(tokens, self.center, self.scale), self.weights)
        return probs


def load_transformer(path):
    with np.load(path, allow_pickle=False) as archive:
        if archive["policy"].item() != POLICY:
            raise ValueError("Unsupported temporal-attention checkpoint")
        center, scale = archive["center"], archive["scale"]
        weights = {
            name: archive[name] for name in archive.files
            if name not in {"policy", "center", "scale"}
        }
    return TemporalAttention(center, scale, weights)


def initialize(rng, time_steps, input_width):
    def layer(rows, cols):
        return (rng.standard_normal((rows, cols)) / np.sqrt(rows)).astype(np.float32)

    return {
        "embed": layer(input_width, WIDTH),
        "position": layer(time_steps, WIDTH) * 0.1,
        "query": layer(WIDTH, WIDTH),
        "key": layer(WIDTH, WIDTH),
        "value": layer(WIDTH, WIDTH),
        "feed_forward": layer(WIDTH, WIDTH),
        "feed_bias": np.zeros(WIDTH, dtype=np.float32),
        "readout": layer(WIDTH, 3) * 0.1,
        "class_bias": np.zeros(3, dtype=np.float32),
    }


def forward(tokens, weights):
    # Attend from the most recent token to the known sequence, including itself.
    encoded = np.tanh(tokens @ weights["embed"] + weights["position"])
    latest = encoded[:, -1]
    query = latest @ weights["query"]
    keys = encoded @ weights["key"]
    values = encoded @ weights["value"]
    attention = softmax((keys * query[:, None, :]).sum(axis=-1) * ATTENTION_SCALE)
    state = latest + (values * attention[:, :, None]).sum(axis=1)
    hidden = np.tanh(state @ weights["feed_forward"] + weights["feed_bias"])
    output = state + hidden
    probabilities = softmax(output @ weights["readout"] + weights["class_bias"])
    return probabilities, (encoded, query, keys, values, attention, state, hidden, output)


def gradients(tokens, labels, sample_weights, weights):
    probabilities, cache = forward(tokens, weights)
    encoded, query, keys, values, attention, state, hidden, output = cache
    probabilities[np.arange(len(labels)), labels] -= 1
    logit_gradient = probabilities * (sample_weights / sample_weights.sum())[:, None]
    output_gradient = logit_gradient @ weights["readout"].T
    hidden_gradient = output_gradient * (1 - hidden**2)
    state_gradient = output_gradient + hidden_gradient @ weights["feed_forward"].T

    value_gradient = attention[:, :, None] * state_gradient[:, None, :]
    attention_gradient = (values * state_gradient[:, None, :]).sum(axis=-1)
    score_gradient = attention * (
        attention_gradient - (attention_gradient * attention).sum(axis=1, keepdims=True)
    )
    key_gradient = score_gradient[:, :, None] * query[:, None, :] * ATTENTION_SCALE
    query_gradient = (score_gradient[:, :, None] * keys).sum(axis=1) * ATTENTION_SCALE
    encoded_gradient = value_gradient @ weights["value"].T + key_gradient @ weights["key"].T
    encoded_gradient[:, -1] += state_gradient + query_gradient @ weights["query"].T
    embed_gradient = encoded_gradient * (1 - encoded**2)
    encoded_flat = encoded.reshape(-1, WIDTH)

    return {
        "embed": tokens.reshape(-1, tokens.shape[-1]).T @ embed_gradient.reshape(-1, WIDTH),
        "position": embed_gradient.sum(axis=0),
        "query": encoded[:, -1].T @ query_gradient,
        "key": encoded_flat.T @ key_gradient.reshape(-1, WIDTH),
        "value": encoded_flat.T @ value_gradient.reshape(-1, WIDTH),
        "feed_forward": state.T @ hidden_gradient,
        "feed_bias": hidden_gradient.sum(axis=0),
        "readout": output.T @ logit_gradient,
        "class_bias": logit_gradient.sum(axis=0),
    }


def fit_transformer(tokens, labels, dates, *, seed=7, initial=None, epochs=EPOCHS):
    tokens = np.asarray(tokens, dtype=np.float32)
    labels = np.asarray(labels)
    dates = np.asarray(dates)
    if (
        tokens.ndim != 3 or not tokens.size or labels.shape != (len(tokens),)
        or dates.shape != labels.shape or labels.dtype.kind not in "iu"
        or np.any((labels < 0) | (labels > 2))
    ):
        raise ValueError("Expected aligned training tokens, Buy/Sell/Hold labels and dates")
    if not isinstance(epochs, (int, np.integer)) or isinstance(epochs, bool) or epochs < 1:
        raise ValueError("Epochs must be a positive integer")

    rng = np.random.default_rng(seed)
    if initial is None:
        valid = np.isfinite(tokens)
        counts = np.maximum(valid.sum(axis=(0, 1)), 1)
        center = (np.where(valid, tokens, 0).sum(axis=(0, 1), dtype=np.float64) / counts).astype(np.float32)
        differences = np.where(valid, tokens - center, 0)
        variance = np.square(differences, dtype=np.float64).sum(axis=(0, 1)) / counts
        scale = np.where(variance > 0, np.maximum(np.sqrt(variance), 1e-6), 1).astype(np.float32)
        weights = initialize(rng, tokens.shape[1], 2 * tokens.shape[2])
    else:
        steps, channels = tokens.shape[1:]
        if (
            not isinstance(initial, TemporalAttention)
            or initial.center.shape != (channels,)
            or initial.scale.shape != (channels,)
            or initial.weights["position"].shape != (steps, WIDTH)
            or initial.weights["embed"].shape != (2 * channels, WIDTH)
        ):
            raise ValueError("Initial checkpoint must match the training token shape")
        # The embedding was fitted to this coordinate system. Copy the
        # checkpoint so independent historical folds cannot mutate it.
        center, scale = initial.center.copy(), initial.scale.copy()
        weights = {name: weight.copy() for name, weight in initial.weights.items()}
    features = standardize(tokens, center, scale)

    _, group, size = np.unique(dates, return_inverse=True, return_counts=True)
    date_weights = (1 / size[group]).astype(np.float32)
    first_moment = {name: np.zeros_like(weight) for name, weight in weights.items()}
    second_moment = {name: np.zeros_like(weight) for name, weight in weights.items()}
    step = 0
    for _ in range(epochs):
        rows = rng.permutation(len(features))
        for offset in range(0, len(rows), BATCH_SIZE):
            batch = rows[offset:offset + BATCH_SIZE]
            updates = gradients(features[batch], labels[batch], date_weights[batch], weights)
            step += 1
            for name, update in updates.items():
                weight = weights[name]
                if weight.ndim == 2:
                    update += WEIGHT_DECAY * weight
                first_moment[name] *= 0.9
                first_moment[name] += 0.1 * update
                second_moment[name] *= 0.999
                second_moment[name] += 0.001 * update**2
                corrected_mean = first_moment[name] / (1 - 0.9**step)
                corrected_variance = second_moment[name] / (1 - 0.999**step)
                weight -= LEARNING_RATE * corrected_mean / (np.sqrt(corrected_variance) + 1e-8)
    return TemporalAttention(center, scale, weights)
