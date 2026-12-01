"""F4 (launcher/setup) usa linkguard: junction (simulada) e recusada."""
import os

from engine.ops import setup_state


def test_setup_state_ignora_arquivo_junction(tmp_path, monkeypatch):
    f = tmp_path / 'setup.json'
    st = setup_state.SetupState(f)
    st.mark('google', 'ok', proof='p', now=1000)
    assert f.exists()
    antes = st._read()
    assert antes != setup_state._empty()
    monkeypatch.setattr(os.path, 'isjunction', lambda p: str(p) == str(f), raising=False)
    assert st._read() == setup_state._empty()
    monkeypatch.undo()
    assert st._read() == antes


def test_launcher_usa_helper_unico():
    from engine.ops import linkguard
    import scripts.launcher_demo_continuo as L
    assert L.is_link is linkguard.is_link
