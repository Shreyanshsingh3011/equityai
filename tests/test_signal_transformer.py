import numpy as np
import pytest

from alpha.signal_transformer import fit_transformer, load_transformer


def test_attention_learns_the_outcome_from_earlier_tokens():
    rng = np.random.default_rng(10)
    labels = np.arange(750) % 3
    tokens = rng.normal(0, 0.15, (len(labels), 5, 4)).astype(np.float32)
    # The current token is label-independent. Earlier patches carry the signal.
    tokens[:, :-1, 0] += (labels - 1)[:, None] * 2
    fit = fit_transformer(tokens[:600], labels[:600], np.arange(600) // 15)
    probabilities = fit.predict_proba(tokens[600:])
    assert np.mean(probabilities.argmax(axis=1) == labels[600:]) > 0.90
    np.testing.assert_allclose(probabilities.sum(axis=1), 1, atol=1e-6)
    assert fit.parameter_count < 5_000


def test_checkpoint_and_inference_never_fit_to_other_prediction_rows(tmp_path):
    rng = np.random.default_rng(12)
    train = rng.normal(0, 1, (90, 4, 3)).astype(np.float32)
    train[:, :, 1] = np.nan
    labels = np.arange(len(train)) % 3
    fit = fit_transformer(train, labels, np.arange(len(train)) // 5)
    token = train[:1].copy()
    mixed = np.concatenate((token, np.full_like(token, 10000)), axis=0)
    prediction = fit.predict_proba(token)
    np.testing.assert_allclose(fit.predict_proba(mixed)[:1], prediction, atol=1e-6)
    assert np.isfinite(prediction).all()
    path = tmp_path / "checkpoint.npz"
    fit.save(path)
    restored = load_transformer(path)
    np.testing.assert_array_equal(restored.predict_proba(token), prediction)


def test_warm_start_updates_an_independent_copy_with_fixed_normalization():
    rng = np.random.default_rng(18)
    tokens = rng.normal(size=(90, 4, 3)).astype(np.float32)
    labels = np.arange(len(tokens)) % 3
    dates = np.arange(len(tokens)) // 6
    initial = fit_transformer(tokens, labels, dates, epochs=2)
    prediction = initial.predict_proba(tokens)
    later_tokens = tokens + 3
    first = fit_transformer(later_tokens, labels, dates, initial=initial, epochs=2)
    second = fit_transformer(later_tokens, labels, dates, initial=initial, epochs=2)
    assert not np.shares_memory(first.center, initial.center)
    assert not np.shares_memory(first.scale, initial.scale)
    np.testing.assert_array_equal(first.center, initial.center)
    np.testing.assert_array_equal(first.scale, initial.scale)
    for name in first.weights:
        assert not np.shares_memory(first.weights[name], initial.weights[name])
        np.testing.assert_array_equal(first.weights[name], second.weights[name])
    assert not np.array_equal(first.weights["embed"], initial.weights["embed"])
    np.testing.assert_array_equal(initial.predict_proba(tokens), prediction)


def test_warm_start_validates_shape_and_epoch_count():
    tokens = np.arange(24, dtype=np.float32).reshape(3, 4, 2)
    labels = np.arange(3)
    with pytest.raises(ValueError, match="positive integer"):
        fit_transformer(tokens, labels, labels, epochs=0)
    initial = fit_transformer(tokens, labels, labels, epochs=1)
    with pytest.raises(ValueError, match="checkpoint must match"):
        fit_transformer(tokens[:, :-1], labels, labels, initial=initial, epochs=1)
