# core_fechamentos.py
import itertools as it
import random
from typing import List, Sequence, Tuple, Optional

# -----------------------------
# Utilitários
# -----------------------------
def longest_run(nums: Sequence[int]) -> int:
    if not nums:
        return 0
    s = set(nums)
    best = 1
    for x in nums:
        if x - 1 not in s:
            y = x
            while y + 1 in s:
                y += 1
            best = max(best, y - x + 1)
    return best

def contar_sequencias(nums: Sequence[int]) -> Tuple[int, int]:
    """
    Retorna (qtde_blocos_3_ou_mais, maior_bloco).
    Conta apenas blocos consecutivos (sem sobreposicao).
    """
    if not nums:
        return 0, 0
    s = sorted(set(nums))
    blocos_3 = 0
    max_run = 1
    i = 0
    n = len(s)
    while i < n:
        j = i
        while j + 1 < n and s[j + 1] == s[j] + 1:
            j += 1
        run_len = j - i + 1
        if run_len >= 3:
            blocos_3 += 1
        if run_len > max_run:
            max_run = run_len
        i = j + 1
    return blocos_3, max_run

def grupos_seq15(seq3: int, max_run: int) -> List[str]:
    if max_run < 3 or max_run > 6:
        return []
    if seq3 > 2:
        return []
    if max_run == 3:
        return ["g55"]
    if max_run == 4:
        return ["g35"]
    if max_run in (5, 6):
        return ["g10"]
    return []

def count_even(nums: Sequence[int]) -> int:
    return sum(1 for n in nums if n % 2 == 0)

def to_line(nums: Sequence[int]) -> str:
    return " ".join(f"{n:02d}" for n in sorted(nums))

# -----------------------------
# Filtros básicos
# -----------------------------
def filtro_soma(jogo: Sequence[int], soma_min: Optional[int], soma_max: Optional[int]) -> bool:
    s = sum(jogo)
    if soma_min is not None and s < soma_min: return False
    if soma_max is not None and s > soma_max: return False
    return True

def filtro_seq_max(jogo: Sequence[int], seq_max: Optional[int]) -> bool:
    if seq_max is None: return True
    return longest_run(sorted(jogo)) <= seq_max

def filtro_paridade(jogo: Sequence[int], pares_min: Optional[int], pares_max: Optional[int]) -> bool:
    p = count_even(jogo)
    if pares_min is not None and p < pares_min: return False
    if pares_max is not None and p > pares_max: return False
    return True

def jogos_com_distancia_minima(jogos: List[List[int]], dist_min: int) -> List[List[int]]:
    """
    Garante que cada jogo escolhido tenha pelo menos 'dist_min'
    dezenas diferentes de todos os jogos já aceitos.
    """
    selecionados = []
    for jogo in jogos:
        valido = True
        sj = set(jogo)
        for ja in selecionados:
            inter = len(sj & set(ja))
            if inter > (15 - dist_min):  # ex: dist_min=3 é máximo 12 iguais
                valido = False
                break
        if valido:
            selecionados.append(jogo)
    return selecionados

def aplica_filtros_basicos(
    jogos: List[List[int]],
    soma_min: Optional[int],
    soma_max: Optional[int],
    seq_max: Optional[int],
    pares_min: Optional[int],
    pares_max: Optional[int],
) -> List[List[int]]:
    out = []
    for j in jogos:
        if not filtro_soma(j, soma_min, soma_max): continue
        if not filtro_seq_max(j, seq_max): continue
        if not filtro_paridade(j, pares_min, pares_max): continue
        out.append(j)
    return out

# -----------------------------
# Novos filtros avançados
# -----------------------------
def filtro_historico(jogos: List[List[int]], max_acertos: int, concursos: List[List[int]]) -> List[List[int]]:
    """
    Remove jogos que tiveram MAIS do que max_acertos com qualquer concurso.
    Ex: max_acertos=13 ? nenhum jogo pode ter 14 ou 15 iguais a algum concurso.
    """
    out = []
    for j in jogos:
        sj = set(j)
        valido = True
        for c in concursos:
            if len(sj & set(c)) > max_acertos:
                valido = False
                break
        if valido:
            out.append(j)
    return out

def filtro_ultimo(jogos: List[List[int]], max_repetidos: int, ultimo: List[int]) -> List[List[int]]:
    """
    Remove jogos que repetem MAIS do que 'max_repetidos' dezenas do último sorteio.
    """
    if not ultimo:
        return jogos
    u = set(ultimo)
    out = []
    for j in jogos:
        if len(set(j) & u) <= max_repetidos:
            out.append(j)
    return out

# -----------------------------
# Fechamentos auxiliares
# -----------------------------
def _comb_exclusoes(n_base: int, k_excluir: int) -> List[Tuple[int, ...]]:
    return list(it.combinations(range(n_base), k_excluir))

def _sample_exclusoes(n_base: int, k_excluir: int, n: int, seed: int | None) -> List[Tuple[int, ...]]:
    allc = _comb_exclusoes(n_base, k_excluir)
    rng = random.Random(seed)
    if n >= len(allc):
        rng.shuffle(allc)
        return allc
    return rng.sample(allc, n)

def _aplicar_exclusoes(base_sorted: List[int], excs: List[Tuple[int, ...]]) -> List[List[int]]:
    jogos = []
    L = len(base_sorted)
    for exc in excs:
        keep = [base_sorted[i] for i in range(L) if i not in exc]
        jogos.append(sorted(keep))
    return jogos

# -----------------------------
# Fechamentos principais
# -----------------------------
def fechamento_18_para_15(base: Sequence[int], n_jogos: Optional[int], estrategia: str, seed: Optional[int]) -> List[List[int]]:
    base_sorted = sorted(base); assert len(base_sorted) == 18
    k_excluir = 3
    if estrategia == "completo":
        excs = _comb_exclusoes(18, k_excluir)
    elif estrategia == "aleatorio":
        excs = _sample_exclusoes(18, k_excluir, n_jogos or 816, seed)
    else:
        excs = _sample_exclusoes(18, k_excluir, n_jogos or 50, seed)
    jogos = _aplicar_exclusoes(base_sorted, excs)
    return jogos[: (n_jogos or len(jogos))]

def fechamento_19_para_15(base: Sequence[int], n_jogos: Optional[int], estrategia: str, seed: Optional[int]) -> List[List[int]]:
    base_sorted = sorted(base); assert len(base_sorted) == 19
    k_excluir = 4
    if estrategia == "completo":
        excs = _comb_exclusoes(19, k_excluir)
    elif estrategia == "aleatorio":
        excs = _sample_exclusoes(19, k_excluir, n_jogos or 200, seed)
    else:
        excs = _sample_exclusoes(19, k_excluir, n_jogos or 10, seed)
    jogos = _aplicar_exclusoes(base_sorted, excs)
    return jogos[: (n_jogos or len(jogos))]

def fechamento_20_para_15(base: Sequence[int], n_jogos: Optional[int], estrategia: str, seed: Optional[int]) -> List[List[int]]:
    base_sorted = sorted(base); assert len(base_sorted) == 20
    k_excluir = 5
    if estrategia == "completo":
        excs = _comb_exclusoes(20, k_excluir)
    elif estrategia == "aleatorio":
        excs = _sample_exclusoes(20, k_excluir, n_jogos or 300, seed)
    else:
        excs = _sample_exclusoes(20, k_excluir, n_jogos or 20, seed)
    jogos = _aplicar_exclusoes(base_sorted, excs)
    return jogos[: (n_jogos or len(jogos))]

def fechamento_21_para_15(base: Sequence[int], n_jogos: Optional[int], estrategia: str, seed: Optional[int]) -> List[List[int]]:
    base_sorted = sorted(base); assert len(base_sorted) == 21
    k_excluir = 6
    if estrategia == "completo":
        excs = _comb_exclusoes(21, k_excluir)
    elif estrategia == "aleatorio":
        excs = _sample_exclusoes(21, k_excluir, n_jogos or 400, seed)
    else:
        excs = _sample_exclusoes(21, k_excluir, n_jogos or 30, seed)
    jogos = _aplicar_exclusoes(base_sorted, excs)
    return jogos[: (n_jogos or len(jogos))]

def fechamento_23_para_15(base: Sequence[int], n_jogos: Optional[int], estrategia: str, seed: Optional[int]) -> List[List[int]]:
    base_sorted = sorted(base); assert len(base_sorted) == 23
    k_excluir = 8
    if estrategia == "completo":
        excs = _comb_exclusoes(23, k_excluir)
    elif estrategia == "aleatorio":
        excs = _sample_exclusoes(23, k_excluir, n_jogos or 300, seed)
    else:
        excs = _sample_exclusoes(23, k_excluir, n_jogos or 50, seed)
    jogos = _aplicar_exclusoes(base_sorted, excs)
    return jogos[: (n_jogos or len(jogos))]
