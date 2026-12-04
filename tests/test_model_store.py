"""A model file that has been changed since it was saved must never be loaded."""
import pytest
from sklearn.linear_model import Ridge

from cassandra.ml import model_store


@pytest.fixture(autouse=True)
def tmp_models(tmp_path, monkeypatch):
    monkeypatch.setenv("CASSANDRA_PROCESSED", str(tmp_path))


def test_round_trip_keeps_settings():
    model = Ridge(alpha=3.0).fit([[0.0], [1.0]], [0.0, 1.0])
    model_store.save(model, "ridge_h5", {"horizon": 5})
    loaded = model_store.load("ridge_h5")
    assert loaded.alpha == 3.0
    assert loaded.predict([[2.0]])[0] == pytest.approx(model.predict([[2.0]])[0])
    assert model_store.info("ridge_h5")["horizon"] == 5


def test_tampered_file_is_refused():
    path = model_store.save(Ridge().fit([[0.0], [1.0]], [0.0, 1.0]), "ridge_h5")
    with path.open("ab") as f:
        f.write(b"malicious payload")
    with pytest.raises(model_store.ModelIntegrityError):
        model_store.load("ridge_h5")


def test_unknown_model_is_refused():
    with pytest.raises(model_store.ModelIntegrityError):
        model_store.load("not_saved")
