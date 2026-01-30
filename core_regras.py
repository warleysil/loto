# core_regras.py (com melhorias solicitadas)
from __future__ import annotations

import random
import math
from itertools import combinations
from multiprocessing import Pool, cpu_count
from typing import Iterable

from core_loto import (
    DB_PATH, obter_concursos, calcular_custo
)
from core_fechamentos import contar_sequencias, grupos_seq15

# =====================
# Parâmetros e regras
# =====================

PRIMOS = {2, 3, 5, 7, 11, 13, 17, 19, 23}

# Probabilidade-alvo por quantidade de pares (peso probabilístico)
PROB_PARES = {5: 0.0717, 6: 0.2061, 7: 0.3090, 8: 0.2535, 9: 0.1171}

# Proporções padrão de repetição com o último (para K != 15)
# (mantidas da sua versão anterior)
PROPORCOES_REP = {
    7: 0.1582,
    8: 0.3246,
    9: 0.3415,
    10: 0.1560,
}

# ======= REGRAS ESPECÍFICAS PARA K = 15 =======
# Máximo permitido de repetidos com o último concurso
MAX_REP_ULTIMO_15 = 10

# Proporções desejadas (somam 1.0): 65% entre 7–8, 35% entre 9–10
# Dividido igualmente dentro de cada faixa.
PROPORCOES_REP_15 = {
    7: 0.25,   # 32,5%
    8: 0.375,   # 32,5%
    9: 0.225,   # 17,5%
    10: 0.15,  # 17,5%
}

# Diferenças mínimas (distância simétrica) para diversidade
# tuple: (mínimo p/ parecidos, mínimo p/ variados)
DIFERENCAS_MIN = {
    15: (4, 5),
    16: (4, 5),
    17: (4, 6),
    18: (4, 7),
    19: (4, 8),
}

# =====================
# Regras de validade
# =====================

def jogo_valido(jogo: tuple[int, ...]) -> bool:
    """
    Valida um jogo por padrões empíricos (pares, sequência, primos, soma, linhas/colunas).
    Usa pesos probabilísticos para pares e algumas heurísticas suaves.
    """
    tam = len(jogo)

    # ---- Pares (com peso probabilístico) ----
    pares = sum(1 for n in jogo if n % 2 == 0)
    if pares not in PROB_PARES:
        return False
    if random.random() > PROB_PARES[pares]:
        return False

    # ---- Sequencias consecutivas (blocos e maior sequencia) ----
    seq_blocks, max_seq = contar_sequencias(jogo)
    if tam == 15:
        if max_seq < 3 or max_seq > 6:
            return False
        if seq_blocks > 2:
            return False
    else:
        if   tam == 19: limite_seq = 8
        elif tam == 18: limite_seq = 7
        elif tam == 17: limite_seq = 6
        elif tam == 16: limite_seq = 5
        else:           limite_seq = 4
        if max_seq > limite_seq:
            return False

    # ---- Primos (faixas aproximadas) ----
    qpr = sum(1 for n in jogo if n in PRIMOS)
    limites_primos = {
        15: (4, 7),
        16: (4, 8),
        17: (5, 8),
        18: (6, 9),
        19: (6, 9),
    }
    lo, hi = limites_primos.get(tam, (0, tam))
    if not (lo <= qpr <= hi):
        return False

    # ---- Soma das dezenas ----
    soma = sum(jogo)
    if   tam == 15 and not (180 <= soma <= 220): return False
    elif tam == 16 and not (195 <= soma <= 230): return False
    elif tam == 17 and not (205 <= soma <= 240): return False
    elif tam == 18 and not (215 <= soma <= 250): return False
    elif tam == 19 and not (215 <= soma <= 260): return False
    # leve viés contra somas altas em 15 dezenas
    if tam == 15 and soma > 210 and random.random() > 0.30:
        return False

    # ---- Linhas/colunas (matriz 5x5) ----
    linhas = [0] * 5
    colunas = [0] * 5
    for n in jogo:
        linhas[(n - 1) // 5] += 1
        colunas[(n - 1) % 5] += 1

    # 70% das vezes: no máx. 4 por linha/coluna e nenhuma zerada
    if random.random() < 0.7:
        if any(l == 0 for l in linhas) or any(c == 0 for c in colunas):
            return False
        if any(l > 4 for l in linhas) or any(c > 4 for c in colunas):
            return False
    else:
        if any(l == 0 for l in linhas) or any(c == 0 for c in colunas):
            return False
        if any(l > 5 for l in linhas) or any(c > 5 for c in colunas):
            return False

    return True

# =====================
# Auxiliares
# =====================

def distancia_minima(j1: tuple[int, ...], j2: tuple[int, ...]) -> int:
    """Distância simétrica entre dois jogos (tamanho do XOR)."""
    return len(set(j1) ^ set(j2))


def limpar_semelhantes(jogos: list[tuple[int, ...]], min_diferenca: int) -> list[tuple[int, ...]]:
    """
    Remove jogos até não restar nenhum par com distância < min_diferenca.
    Estratégia: varre pares; ao remover, reinicia a varredura (garantia forte).
    """
    j = jogos[:]
    while True:
        removeu = False
        # como a lista muda, reiniciamos sempre que removemos
        for i, k in combinations(range(len(j)), 2):
            if distancia_minima(j[i], j[k]) < min_diferenca:
                j.pop(k)
                removeu = True
                break
        if not removeu:
            return j


def repetidos_com_ultimo(jogo: tuple[int, ...], ultimo_set: set[int]) -> int:
    return len(set(jogo) & ultimo_set)


def _freq_weights(concursos: list[list[int]], janela: int) -> dict[int, float]:
    """Pesos simples por frequencia na janela (com suavizacao)."""
    pesos = {n: 0.0 for n in range(1, 26)}
    if janela <= 0:
        return pesos
    counts = {n: 0 for n in range(1, 26)}
    for c in concursos[-janela:]:
        for n in c:
            counts[n] += 1
    denom = janela + 25  # suavizacao
    for n in counts:
        pesos[n] = (counts[n] + 1) / denom
    return pesos


def _score_jogo(jogo: tuple[int, ...], w_long: dict[int, float], w_short: dict[int, float]) -> float:
    """Score combinado: longo prazo (100) + curto prazo (7)."""
    score = 0.0
    for n in jogo:
        score += w_long.get(n, 0.0) * 1.0
        score += w_short.get(n, 0.0) * 1.4
    return score


def _validador_worker(args):
    jogo, concursos, max_acertos, ultimo_set = args
    # máximo de acertos contra todo histórico
    max_hit = 0
    sjogo = set(jogo)
    for c in concursos:
        hit = len(sjogo & set(c))
        if hit > max_hit:
            max_hit = hit
            if max_hit > max_acertos:
                return None
    rep = len(sjogo & ultimo_set)
    return (jogo, max_hit, rep)


def filtrar_jogos_multiprocess(jogos_iter, concursos, max_acertos_permitido, ultimo_concurso_set):
    """Retorna [(jogo, max_acertos, repetidos_com_ultimo)] aprovados."""
    with Pool(cpu_count()) as pool:
        out = pool.map(
            _validador_worker,
            [(j, concursos, max_acertos_permitido, ultimo_concurso_set) for j in jogos_iter],
            chunksize=256,
        )
    return [x for x in out if x is not None]

# =====================
# Seleção por proporções e diversidade
# =====================

def _selecionar_por_proporcao(candidatos, qtd, proporcoes, oversample_factor: int = 8):
    """
    Retorna uma lista >= 'qtd' (oversample) respeitando as proporções desejadas.
    candidatos: [(jogo, max_acertos, repetidos)]
    proporcoes: dict {valor_repetidos: proporcao}
    """
    # agrupa por repetição com o último
    grupos: dict[int, list[tuple[tuple[int, ...], int, int]]] = {}
    for tupla in candidatos:
        rep = tupla[2]
        grupos.setdefault(rep, []).append(tupla)
    for g in grupos.values():
        if g and len(g[0]) >= 4:
            g.sort(key=lambda t: t[3], reverse=True)
        else:
            random.shuffle(g)

    alvo = max(qtd * oversample_factor, qtd)
    selec = []
    faltante_total = alvo

    # 1) aplica cotas alvo para cada grupo conhecido
    for rep, prop in proporcoes.items():
        quota = int(round(alvo * prop))
        lote = grupos.get(rep, [])
        take = min(quota, len(lote))
        selec.extend(lote[:take])
        faltante_total -= take

    # 2) completa com o restante (priorizando menor repetição), inclusive grupos não mapeados
    if faltante_total > 0:
        chaves = sorted(grupos.keys())
        resto = []
        for rep in chaves:
            resto.extend(grupos[rep][:])
        if resto and len(resto[0]) >= 4:
            resto.sort(key=lambda t: t[3], reverse=True)
        else:
            random.shuffle(resto)
        selec.extend(resto[:faltante_total])

    return selec  # pode ser > qtd (intencional)

def _aplicar_diversidade(selecionados, dezenas_por_jogo, alvo_total,
                         pct_parecidos: float = 0.30,
                         forcar_preencher: bool = True):
    """
    Mistura de variados vs parecidos. Se não alcançar 'alvo_total' apenas com as
    distâncias mínimas, completa ignorando distância para não travar.
    """
    dif_parecidos, dif_variados = DIFERENCAS_MIN.get(dezenas_por_jogo, (4, 5))
    qtd_parecidos = int(alvo_total * pct_parecidos)
    qtd_variados  = alvo_total - qtd_parecidos

    base = list(selecionados)
    if base and len(base[0]) >= 4:
        base.sort(key=lambda t: t[3], reverse=True)
    else:
        random.shuffle(base)

    sorteados: list[tuple[tuple[int, ...], int, int]] = []
    seq_targets = None
    seq_counts = {}
    if dezenas_por_jogo == 15:
        weights = {"g55": 0.55, "g35": 0.35, "g10": 0.10}
        raw = {g: alvo_total * w for g, w in weights.items()}
        seq_targets = {g: int(math.floor(v)) for g, v in raw.items()}
        rest = alvo_total - sum(seq_targets.values())
        if rest > 0:
            fracs = sorted(((raw[g] - seq_targets[g], g) for g in seq_targets), reverse=True)
            for i in range(rest):
                seq_targets[fracs[i % len(fracs)][1]] += 1
        seq_counts = {g: 0 for g in seq_targets}

    def _pick_group(groups, allow_overflow: bool):
        if not seq_targets:
            return None
        if not groups:
            return None
        if not allow_overflow:
            avail = [g for g in groups if seq_counts.get(g, 0) < seq_targets.get(g, 0)]
            if not avail:
                return None
            if "g55" in avail:
                return "g55"
            return max(avail, key=lambda g: seq_targets[g] - seq_counts[g])
        # overflow: balance pelo menor preenchimento relativo
        return min(groups, key=lambda g: seq_counts.get(g, 0) / max(seq_targets.get(g, 1), 1))

    def _pode_usar(tup, allow_overflow: bool):
        jogo = tup[0]
        if not seq_targets:
            return True, None
        seq3, max_run = contar_sequencias(jogo)
        groups = grupos_seq15(seq3, max_run)
        if not groups:
            return False, None
        group = _pick_group(groups, allow_overflow)
        if group is None:
            return False, None
        return True, group

    # 1) variados (dif >= dif_variados)
    for tup in base:
        if len(sorteados) >= qtd_variados:
            break
        if all(distancia_minima(tup[0], s[0]) >= dif_variados for s in sorteados):
            ok, group = _pode_usar(tup, allow_overflow=False)
            if not ok:
                continue
            sorteados.append(tup)
            if group:
                seq_counts[group] = seq_counts.get(group, 0) + 1

    # 2) parecidos (dif >= dif_parecidos)
    for tup in base:
        if len(sorteados) >= alvo_total:
            break
        if all(distancia_minima(tup[0], s[0]) >= dif_parecidos for s in sorteados):
            ok, group = _pode_usar(tup, allow_overflow=False)
            if not ok:
                continue
            sorteados.append(tup)
            if group:
                seq_counts[group] = seq_counts.get(group, 0) + 1

    # 3) fallback: completa ignorando a distância
    if forcar_preencher and len(sorteados) < alvo_total:
        usados = set(id(x) for x in sorteados)
        for tup in base:
            if len(sorteados) >= alvo_total:
                break
            if id(tup) not in usados:
                ok, group = _pode_usar(tup, allow_overflow=True)
                if not ok:
                    continue
                sorteados.append(tup)
                if group:
                    seq_counts[group] = seq_counts.get(group, 0) + 1

    return sorteados[:alvo_total]

# =====================
# Gerador principal
# =====================

def gerar_jogos_filtrados(
    numeros_selecionados: list[int] | set[int],
    dezenas_por_jogo: int,
    qtd_jogos: int,
    db_path: str = DB_PATH,
    max_acertos_permitido: int = 13,
    usar_multiprocess: bool = True,
    seed: int | None = None,
):
    """
    Pipeline:
      1) Gera combinações de 'dezenas_por_jogo' a partir de 'numeros_selecionados'
      2) Aplica 'jogo_valido'
      3) Filtra por histórico real (máx. acertos) e calcula repetidos com o último
      4) Seleciona nas proporções de repetição com o último concurso
      5) Diversidade + limpeza global por distância
    Retorna:
      jogos_exibicao (linhas formatadas), custo_total (float), jogos_puros (lista de listas)
    """
    if seed is not None:
        random.seed(seed)

    sel = sorted(set(numeros_selecionados))
    if len(sel) < dezenas_por_jogo:
        return [], 0.0, []

    concursos = obter_concursos(db_path)
    if not concursos:
        return [], 0.0, []

    janela_long = min(100, len(concursos))
    janela_short = min(7, len(concursos))
    w_long = _freq_weights(concursos, janela_long)
    w_short = _freq_weights(concursos, janela_short)

    # 1) Combinações + 2) Filtros locais
    validos: list[tuple[int, ...]] = []
    max_scan = 800_000                         # limite superior de escaneio
    alvo_validos = max(qtd_jogos * 30, 8_000)  # material razoável p/ diversidade
    for i, comb in enumerate(combinations(sel, dezenas_por_jogo), 1):
        if jogo_valido(comb):
            validos.append(comb)
            if len(validos) >= alvo_validos:
                break
        if i >= max_scan:
            break

    if not validos:
        return [], 0.0, []

    ultimo_set = set(concursos[-1])

    # 3) Histórico real (máx. acertos) + repetidos com o último
    if usar_multiprocess and len(validos) > 10_000:
        avaliados = filtrar_jogos_multiprocess(validos, concursos, max_acertos_permitido, ultimo_set)
        if avaliados:
            avaliados = [(j, mh, rep, _score_jogo(j, w_long, w_short)) for j, mh, rep in avaliados]
    else:
        avaliados = []
        for j in validos:
            max_hit = 0
            sj = set(j)
            aborta = False
            for c in concursos:
                hit = len(sj & set(c))
                if hit > max_hit:
                    max_hit = hit
                    if max_hit > max_acertos_permitido:
                        aborta = True
                        break
            if not aborta:
                rep = repetidos_com_ultimo(j, ultimo_set)
                avaliados.append((j, max_hit, rep, _score_jogo(j, w_long, w_short)))

    if not avaliados:
        return [], 0.0, []

    # 3.1) Regras específicas para cartela de 15
    if dezenas_por_jogo == 15:
        # mantém apenas repetidos de 7 a 10 e aplica teto de 10
        avaliados = [t for t in avaliados if 7 <= t[2] <= MAX_REP_ULTIMO_15]
        if not avaliados:
            return [], 0.0, []
        proporcoes = PROPORCOES_REP_15
    else:
        proporcoes = PROPORCOES_REP

    # 4) Seleção nas proporções (com oversample)
    candidatos = _selecionar_por_proporcao(avaliados, qtd_jogos, proporcoes)

    # 5) Diversidade
    sorteados = _aplicar_diversidade(
        candidatos,
        dezenas_por_jogo,
        qtd_jogos,
    )
    if not sorteados:
        return [], 0.0, []

    # === Limpeza global por distância mínima (todos × todos) ===
    min_diff_alvo = DIFERENCAS_MIN.get(dezenas_por_jogo, (4, 5))[0]  # usa o "parecidos" como piso
    jogs = [t[0] for t in sorteados]  # só as dezenas
    jogs = limpar_semelhantes(jogs, min_diff_alvo)

    # Relaxa se necessário (4 -> 2) e tenta preencher
    if len(jogs) < qtd_jogos:
        for relax in (min_diff_alvo - 2, 2):
            if relax >= 2 and len(jogs) < qtd_jogos:
                jogs = limpar_semelhantes([t[0] for t in sorteados], relax)
            if len(jogs) >= qtd_jogos:
                break

    # Completa sem distância (último recurso)
    if len(jogs) < qtd_jogos:
        vistos = {tuple(x) for x in jogs}
        for t in candidatos:
            if len(jogs) >= qtd_jogos:
                break
            if tuple(t[0]) not in vistos:
                jogs.append(t[0]); vistos.add(tuple(t[0]))

    # Remonta pares (jogo, max_hit, rep)
    mapa = {tuple(t[0]): (t[0], t[1], t[2]) for t in sorteados}
    sorteados = [mapa[tuple(j)] for j in jogs[:qtd_jogos]]

    # Saída formatada + custo
    linhas = []
    jogos_puros = []
    for i, (jogo, max_hit, rep) in enumerate(sorteados, 1):
        linhas.append(
            f"{i:>3}: " + " ".join(f"{n:02d}" for n in sorted(jogo)) +
            f"  → Rep.c/último: {rep}  → Máx.acertos: {max_hit}"
        )
        jogos_puros.append(list(jogo))

    custo = calcular_custo(len(jogos_puros), dezenas_por_jogo)
    return linhas, custo, jogos_puros

