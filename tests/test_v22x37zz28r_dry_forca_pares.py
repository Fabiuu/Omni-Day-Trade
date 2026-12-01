from scripts.aceite_1_live_demo import forca_pares_dry

U = ['frxEURUSD', 'frxUSDJPY', 'frxUSDCAD', 'frxUSDCHF', 'frxUSDPLN']
ENV = {'ODT_DRY_FORCA_PARES': 'frxUSDJPY,frxUSDCAD,frxUSDCHF'}


def test_sem_env_legado_none():
    assert forca_pares_dry({}, True, 'DEMO', U, 900) is None
    assert forca_pares_dry({'ODT_DRY_FORCA_PARES': ' '}, True, 'DEMO', U, 900) is None


def test_exige_dry_dispatch_e_demo():
    assert forca_pares_dry(ENV, False, 'DEMO', U, 900) == []
    assert forca_pares_dry(ENV, True, None, U, 900) == []
    assert forca_pares_dry(ENV, True, 'REAL', U, 900) == []


def test_um_par_por_borda_rotativo():
    out = [forca_pares_dry(ENV, True, 'DEMO', U, 900 * k)[0] for k in range(3, 9)]
    assert sorted(set(out)) == ['frxUSDCAD', 'frxUSDCHF', 'frxUSDJPY']
    assert out[0:3] == out[3:6]
    assert all(len(forca_pares_dry(ENV, True, 'DEMO', U, 900 * k)) == 1 for k in range(5))


def test_par_fora_do_universo_ignorado_e_vazio_fail_closed():
    e = {'ODT_DRY_FORCA_PARES': 'frxXXXYYY,frxUSDJPY'}
    assert forca_pares_dry(e, True, 'DEMO', U, 1800) == ['frxUSDJPY']
    assert forca_pares_dry({'ODT_DRY_FORCA_PARES': 'frxXXXYYY'}, True, 'DEMO', U, 900) == []
    assert forca_pares_dry(ENV, True, 'DEMO', U, None) == []
