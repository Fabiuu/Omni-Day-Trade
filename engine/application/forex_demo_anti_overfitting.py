
"""Offline anti-overfitting validation; OFF by default; walk-forward with real payout; PBO and deflated Sharpe; seal 'not_trustworthy' on any doubt; authority always 'none'; no IO."""

import math
import re


def _net_returns(outcomes, *, payout):
    if type(payout) is not float or not math.isfinite(payout) or not (0 < payout < 1):
        raise ValueError('explicit_real_payout_required')
    if type(outcomes) is not list:
        raise ValueError('explicit_real_payout_required')
    for o in outcomes:
        if type(o) is not int or o not in (1, -1):
            raise ValueError('explicit_real_payout_required')
    return [payout if o == 1 else -1.0 for o in outcomes]


class AntiOverfittingReport:
    __slots__ = ('folds', 'pbo', 'deflated_sharpe', 'seal', 'authority')

    def __init__(self, folds, pbo, deflated_sharpe, seal, authority):
        self.folds = folds
        self.pbo = pbo
        self.deflated_sharpe = deflated_sharpe
        self.seal = seal
        self.authority = authority

    def diagnostic(self):
        return {
            'folds': self.folds,
            'pbo': self.pbo,
            'deflated_sharpe': self.deflated_sharpe,
            'seal': self.seal,
            'authority': self.authority,
        }


def validate_anti_overfitting(*, strategies, n_folds, payout):
    if type(strategies) is not dict:
        raise ValueError('anti_overfitting_evidence_required')
    if len(strategies) < 2:
        raise ValueError('anti_overfitting_evidence_required')
    pattern = re.compile(r'^[a-z0-9_]{1,64}$')
    for k, v in strategies.items():
        if type(k) is not str or not pattern.match(k):
            raise ValueError('anti_overfitting_evidence_required')
        if type(v) is not list or len(v) < 20:
            raise ValueError('anti_overfitting_evidence_required')
        for o in v:
            if type(o) is not int or o not in (1, -1):
                raise ValueError('anti_overfitting_evidence_required')

    if type(n_folds) is not int or n_folds < 4 or n_folds > 16:
        raise ValueError('explicit_walk_forward_folds_required')

    min_len = n_folds * 2 * 2
    for v in strategies.values():
        if len(v) < min_len:
            raise ValueError('explicit_walk_forward_folds_required')

    net_returns_map = {}
    for k, v in strategies.items():
        net_returns_map[k] = _net_returns(v, payout=payout)

    n_strategies = len(strategies)
    strategy_ids = sorted(strategies.keys())
    n_outcomes = len(next(iter(strategies.values())))
    block_size = n_outcomes // (n_folds * 2)
    blocks = []
    for i in range(n_folds * 2):
        start = i * block_size
        end = start + block_size
        blocks.append((start, end))

    oos_means_chosen = []
    oos_returns_chosen = []
    all_oos_means_per_fold = []
    all_oos_returns_per_strategy = {sid: [] for sid in strategy_ids}

    for f in range(n_folds):
        test_start, test_end = blocks[n_folds + f]
        in_sample_indices = []
        for i in range(n_folds + f):
            in_sample_indices.extend(range(blocks[i][0], blocks[i][1]))

        in_sample_means = {}
        for sid in strategy_ids:
            rets = [net_returns_map[sid][i] for i in in_sample_indices]
            in_sample_means[sid] = sum(rets) / len(rets) if rets else float('-inf')

        best_sid = max(strategy_ids, key=lambda sid: (in_sample_means[sid], -ord(sid[0]) if sid else 0))
        best_sid = min([sid for sid in strategy_ids if in_sample_means[sid] == in_sample_means[best_sid]])

        oos_indices = list(range(test_start, test_end))
        oos_rets_chosen = [net_returns_map[best_sid][i] for i in oos_indices]
        oos_mean_chosen = sum(oos_rets_chosen) / len(oos_rets_chosen) if oos_rets_chosen else 0.0

        oos_means = {}
        for sid in strategy_ids:
            oos_rets = [net_returns_map[sid][i] for i in oos_indices]
            oos_mean = sum(oos_rets) / len(oos_rets) if oos_rets else 0.0
            oos_means[sid] = oos_mean
            all_oos_returns_per_strategy[sid].extend(oos_rets)

        all_oos_means_per_fold.append(oos_means)
        oos_means_chosen.append(oos_mean_chosen)
        oos_returns_chosen.extend(oos_rets_chosen)

    pbo_count = 0
    for f in range(n_folds):
        oos_means = all_oos_means_per_fold[f]
        ordered = sorted(oos_means.values())
        mid = len(ordered) // 2
        if len(ordered) % 2 == 0:
            median_val = (ordered[mid - 1] + ordered[mid]) / 2
        else:
            median_val = ordered[mid]
        if oos_means_chosen[f] < median_val:
            pbo_count += 1
    pbo = pbo_count / n_folds if n_folds > 0 else 0.0

    n_obs = len(oos_returns_chosen)
    if n_obs > 1:
        mean_ret = sum(oos_returns_chosen) / n_obs
        var = sum((x - mean_ret) ** 2 for x in oos_returns_chosen) / (n_obs - 1)
        std = math.sqrt(var) if var > 0 else 0.0
        sharpe = mean_ret / std if std > 0 else 0.0
    else:
        sharpe = 0.0

    cross_sectional_sharpes = []
    for sid in strategy_ids:
        rets = all_oos_returns_per_strategy[sid]
        if len(rets) > 1:
            m = sum(rets) / len(rets)
            v = sum((x - m) ** 2 for x in rets) / (len(rets) - 1)
            s = math.sqrt(v) if v > 0 else 0.0
            cross_sectional_sharpes.append(m / s if s > 0 else 0.0)
        else:
            cross_sectional_sharpes.append(0.0)

    cross_sectional_std = 0.0
    if len(cross_sectional_sharpes) > 1:
        mcs = sum(cross_sectional_sharpes) / len(cross_sectional_sharpes)
        vcs = sum((x - mcs) ** 2 for x in cross_sectional_sharpes) / (len(cross_sectional_sharpes) - 1)
        cross_sectional_std = math.sqrt(vcs) if vcs > 0 else 0.0

    expected_max_sharpe = math.sqrt(2 * math.log(n_strategies)) * cross_sectional_std if n_strategies > 1 else 0.0

    if n_obs > 1:
        mean_ret = sum(oos_returns_chosen) / n_obs
        m2 = sum((x - mean_ret) ** 2 for x in oos_returns_chosen)
        m3 = sum((x - mean_ret) ** 3 for x in oos_returns_chosen)
        m4 = sum((x - mean_ret) ** 4 for x in oos_returns_chosen)
        var = m2 / (n_obs - 1)
        std = math.sqrt(var) if var > 0 else 0.0
        skew = (m3 / n_obs) / (std ** 3) if std > 0 else 0.0
        kurt = (m4 / n_obs) / (std ** 4) if std > 0 else 0.0
        se_sq = (1 - skew * sharpe + (kurt - 1) / 4 * sharpe ** 2) / (n_obs - 1)
        se = math.sqrt(se_sq) if se_sq > 0 and math.isfinite(se_sq) else 0.0
    else:
        se = 0.0

    if se <= 0 or not math.isfinite(se):
        dsr = -1e9
    else:
        dsr = (sharpe - expected_max_sharpe) / se

    seal = 'not_trustworthy' if pbo > 0.5 or dsr <= 0 else 'preliminary_offline_only'
    authority = 'none'

    return AntiOverfittingReport(
        folds=n_folds,
        pbo=pbo,
        deflated_sharpe=dsr,
        seal=seal,
        authority=authority,
    )


def create_anti_overfitting_validator(*, enabled=False, **kwargs):
    if type(enabled) is not bool:
        raise ValueError('strict_anti_overfitting_flag_required')
    if not enabled:
        return None
    return validate_anti_overfitting(**kwargs)


def encolhimentos(pesos, recentes, *, min_recente=20, z_limiar=1.64, encolhe=0.5):
    """Lista de {feature, w_antes, w_depois, z} dos pesos aprendidos que
    divergem da amostra recente. Pura, sem IO. pesos = {f: {weight,hits,
    misses}}; recentes = {f: (acertos, erros)} das ultimas N ops. O peso so
    anda em direcao a 1.0 (combinacao convexa), nunca cruza nem sai de
    [min(w,1), max(w,1)]. Entrada invalida = lista vazia."""
    out = []
    try:
        if type(pesos) is not dict or type(recentes) is not dict:
            return out
        if not (0.0 <= encolhe <= 1.0) or not min_recente >= 1:
            return out
        for f in sorted(pesos):
            info = pesos[f]
            rec = recentes.get(f)
            if type(info) is not dict or type(rec) is not tuple or len(rec) != 2:
                continue
            w = info.get('weight')
            h, m = info.get('hits'), info.get('misses')
            hr, mr = rec
            if any(type(x) is not int or isinstance(x, bool) or x < 0 for x in (h, m, hr, mr)):
                continue
            if type(w) is not float or not math.isfinite(w):
                continue
            n_h, n_r = h + m, hr + mr
            if n_h < min_recente or n_r < min_recente:
                continue
            p_h, p_r = h / n_h, hr / n_r
            p = (h + hr) / (n_h + n_r)
            var = p * (1.0 - p) * (1.0 / n_h + 1.0 / n_r)
            if var <= 0.0:
                continue
            z = (p_r - p_h) / math.sqrt(var)
            if abs(z) > z_limiar:
                novo = 1.0 + (w - 1.0) * encolhe
                out.append({'feature': f, 'w_antes': round(w, 4),
                            'w_depois': round(novo, 4), 'z': round(z, 3)})
    except Exception:
        return []
    return out


def modula_pesos(pesos, recentes, *, min_recente=20, z_limiar=1.64, encolhe=0.5):
    """Copia de `pesos` com os pesos divergentes encolhidos em direcao a 1.0
    (so modula: hits/misses e as demais features intactos). Falha = pesos."""
    try:
        novos = {f: dict(i) if type(i) is dict else i for f, i in pesos.items()}
        for e in encolhimentos(pesos, recentes, min_recente=min_recente,
                               z_limiar=z_limiar, encolhe=encolhe):
            novos[e['feature']]['weight'] = e['w_depois']
        return novos
    except Exception:
        return pesos


def compare_nightly_demo_fold(cases, *, environment, trained_through, test_start,
                              test_end, as_of, embargo_s, min_paired, min_coverage):
    """Diagnostic only, from ledger-verified receipts and frozen decisions.

    Each case requires proof for the side each policy picked. No model is
    switched here; absence of a side never implies its result is opposite.
    """
    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_proof_demo_only')
    if (any(type(t) is not int or t <= 0 for t in
            (trained_through, test_start, test_end, as_of, embargo_s, min_paired))
            or not trained_through + embargo_s <= test_start < test_end <= as_of
            or type(min_coverage) not in (int, float) or not 0 < min_coverage <= 1
            or type(cases) not in (list, tuple) or len(cases) > 4096):
        raise ValueError('invalid_nightly_proof_window')
    sides = ('CALL', 'PUT')
    seen = set()
    eligible = 0
    measured = []
    for row in cases:
        if type(row) is not dict:
            raise ValueError('invalid_nightly_proof_case')
        case = row.get('case')
        decided, expires, known = (row.get(f) for f in ('decided', 'expires', 'known'))
        if (type(case) is not str or not case or len(case) > 128 or case in seen
                or type(decided) is not int or type(expires) is not int
                or not test_start <= decided < test_end or not decided < expires
                or expires - decided > embargo_s
                or (known is not None and (type(known) is not int or known < expires))):
            raise ValueError('invalid_nightly_proof_case')
        seen.add(case)
        eligible += 1
        if known is None or known > as_of:
            continue
        observed, stake = row.get('observed'), row.get('stake')
        a, b = row.get('candidate'), row.get('current')
        if (type(observed) is not dict or type(a) is not str or type(b) is not str
                or a not in sides or b not in sides
                or a not in observed or b not in observed):
            continue
        profit_a, profit_b = observed[a], observed[b]
        if (any(type(v) not in (int, float) or abs(v) > 10**12 or not math.isfinite(v)
                for v in (stake, profit_a, profit_b)) or not 0 < stake
                or profit_a < -stake or profit_b < -stake):
            continue
        returns = (profit_a / stake, profit_b / stake)
        if all(math.isfinite(v) and abs(v) <= 10**12 for v in returns):
            measured.append(returns)
    n = len(measured)
    a = math.fsum(x for x, _ in measured) / n if n else None
    b = math.fsum(y for _, y in measured) / n if n else None
    coverage = n / eligible if eligible else 0.0
    status = ('amostra_insuficiente' if n < min_paired or coverage < min_coverage else
              'melhor' if a > b else 'pior' if a < b else 'empate')
    return dict(status=status, n=n, eligible=eligible, cobertura=coverage, retorno_nova=a,
                retorno_atual=b, authority='none')


def compare_nightly_demo_walk_forward(windows, *, environment, embargo_s,
                                       min_paired, min_coverage):
    """Compare forward-only, disjoint windows. Any inadequate fold vetoes the proof."""
    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_proof_demo_only')
    if type(windows) not in (list, tuple) or not 2 <= len(windows) <= 16:
        raise ValueError('invalid_nightly_proof_windows')
    seen = set()
    reports = []
    prev = None
    for window in windows:
        if type(window) is not dict or set(window) != {
                'cases', 'trained_through', 'test_start', 'test_end', 'as_of'}:
            raise ValueError('invalid_nightly_proof_window')
        report = compare_nightly_demo_fold(**window, environment=environment,
            embargo_s=embargo_s, min_paired=min_paired, min_coverage=min_coverage)
        if prev and (window['test_start'] < prev['test_end'] or
                     window['trained_through'] <= prev['trained_through']):
            raise ValueError('overlapping_nightly_proof_windows')
        cases = {row['case'] for row in window['cases']}
        if seen & cases:
            raise ValueError('duplicate_nightly_case_across_windows')
        prev = window
        seen |= cases
        reports.append(report)
    n = sum(report['n'] for report in reports)
    total = sum(report['eligible'] for report in reports)
    usable = [report for report in reports if report['n']]
    new, current = (math.fsum(r[key] * r['n'] for r in usable) / n if n else None
                    for key in ('retorno_nova', 'retorno_atual'))
    deltas = [r['retorno_nova'] - r['retorno_atual'] for r in usable]
    spread = max(deltas) - min(deltas) if len(deltas) >= 2 else None
    return dict(status=('amostra_insuficiente' if any(
        r['status'] == 'amostra_insuficiente' for r in reports) else
        'melhor' if new > current else 'pior' if new < current else 'empate'),
        n=n, cobertura=n/total if total else 0.0, estabilidade=spread,
        retorno_nova=new, retorno_atual=current, authority='none')
