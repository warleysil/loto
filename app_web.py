import json
import math
import os
import random
import re
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import combinations
from typing import Optional, List, Dict, Any, Tuple
from urllib.parse import urlparse

import requests

from core_loto import (
    DB_PATH,
    criar_banco,
    qtd_concursos_no_banco,
    baixar_concursos_e_salvar,
    obter_concursos,
    obter_concursos_com_ids,
    obter_ultimo_concurso,
    obter_ultimo_concurso_id,
    apagar_ultimo_concurso,
    obter_numeros_mortos,
    get_numeros_quentes,
    get_numeros_frios,
    calcular_custo,
    salvar_conjunto_jogos,
    listar_jogos_salvos,
    apagar_jogo_salvo,
)
from core_regras import gerar_jogos_filtrados
from core_fechamentos import (
    fechamento_18_para_15,
    fechamento_19_para_15,
    fechamento_20_para_15,
    fechamento_21_para_15,
    fechamento_23_para_15,
    aplica_filtros_basicos,
    count_even,
    longest_run,
    to_line,
    contar_sequencias,
    grupos_seq15,
    jogos_com_distancia_minima,
    filtro_historico,
    filtro_ultimo,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"
OPENAI_DEFAULT_MODEL = "gpt-4o-mini"
OPENAI_TIMEOUT = 60
DEEPSEEK_API_URL = "https://api.deepseek.com/v1/chat/completions"
DEEPSEEK_DEFAULT_MODEL = "deepseek-chat"
AI_JANELA_DEFAULT = 30
AI_BASE_CANDIDATES = 6
AI_FILTER_TRIALS = 24
AI_HIST_HIT_TARGET = 11

DEFAULT_PREMIOS = {11: 7.5, 12: 14.0, 13: 35.0, 14: 1500.0}
_CONFIG_CACHE: Optional[Dict[str, Any]] = None


def _load_config() -> Dict[str, Any]:
    global _CONFIG_CACHE
    if _CONFIG_CACHE is not None:
        return _CONFIG_CACHE
    data: Dict[str, Any] = {}
    try:
        if os.path.isfile(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
    except Exception:
        data = {}
    _CONFIG_CACHE = data if isinstance(data, dict) else {}
    return _CONFIG_CACHE


def _save_config(data: Dict[str, Any]) -> None:
    global _CONFIG_CACHE
    _CONFIG_CACHE = data
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_premios_config() -> Dict[int, float]:
    cfg = _load_config()
    raw = cfg.get("premios", {})
    out = DEFAULT_PREMIOS.copy()
    if isinstance(raw, dict):
        for k in out:
            val = raw.get(str(k), raw.get(k))
            try:
                num = float(val)
            except (TypeError, ValueError):
                continue
            if num >= 0:
                out[k] = num
    return out


def set_premios_config(premios: Dict[int, float]) -> Dict[int, float]:
    clean: Dict[str, float] = {}
    for k in DEFAULT_PREMIOS.keys():
        try:
            val = float(premios.get(k))
        except (TypeError, ValueError):
            val = DEFAULT_PREMIOS[k]
        if val < 0:
            val = DEFAULT_PREMIOS[k]
        clean[str(k)] = val
    cfg = _load_config()
    cfg["premios"] = clean
    _save_config(cfg)
    return {int(k): v for k, v in clean.items()}

AI_PROVIDER_CONFIG = {
    "openai": {
        "label": "OpenAI",
        "api_url": OPENAI_API_URL,
        "env_key": "OPENAI_API_KEY",
        "default_model": OPENAI_DEFAULT_MODEL,
        "models": [OPENAI_DEFAULT_MODEL, "gpt-4o", "gpt-4.1-mini"],
    },
    "deepseek": {
        "label": "DeepSeek",
        "api_url": DEEPSEEK_API_URL,
        "env_key": "DEEPSEEK_API_KEY",
        "default_model": DEEPSEEK_DEFAULT_MODEL,
        "models": [DEEPSEEK_DEFAULT_MODEL, "deepseek-reasoner"],
    },
}


def _safe_join(base_dir: str, path: str) -> Optional[str]:
    clean = path.lstrip("/\\")
    full = os.path.normpath(os.path.join(base_dir, clean))
    try:
        common = os.path.commonpath([full, base_dir])
    except ValueError:
        return None
    if common != base_dir:
        return None
    return full


def _coerce_int(value, default: int, min_val: int, max_val: int) -> int:
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return max(min_val, min(max_val, num))


def _unique_sorted(nums, min_val: int, max_val: int) -> list[int]:
    out = []
    for n in nums or []:
        try:
            v = int(n)
        except (TypeError, ValueError):
            continue
        if min_val <= v <= max_val:
            out.append(v)
    return sorted(set(out))


def _format_nums(nums: list[int]) -> str:
    return " ".join(f"{n:02d}" for n in sorted(nums))


def _format_moeda(valor: float, approx: bool = False) -> str:
    texto = f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"~ {texto}" if approx else texto


def normalizar_dezenas(raw) -> List[int]:
    nums: List[int] = []
    if isinstance(raw, str):
        for p in re.findall(r"\d{1,2}", raw):
            v = int(p)
            if 1 <= v <= 25:
                nums.append(v)
    else:
        for p in (raw or []):
            try:
                v = int(p)
            except Exception:
                continue
            if 1 <= v <= 25:
                nums.append(v)
    return sorted(set(nums))


def _parse_blocos_excluir(texto: str) -> List[set[int]]:
    blocos: List[set[int]] = []
    for chunk in re.split(r"[;\n]+", texto or ""):
        nums = normalizar_dezenas(chunk)
        if nums:
            blocos.append(set(nums))
    return blocos


def _freq_map(concursos: List[List[int]]) -> Dict[int, int]:
    freq = {n: 0 for n in range(1, 26)}
    for dezenas in concursos or []:
        for n in dezenas:
            if 1 <= n <= 25:
                freq[n] = freq.get(n, 0) + 1
    return freq


def _pick_numbers(
    pool: List[int],
    k: int,
    rng: random.Random,
    weights: Dict[int, int],
    random_pct: int,
) -> List[int]:
    if k <= 0:
        return []
    pool_sorted = sorted(set(pool))
    if k >= len(pool_sorted):
        return pool_sorted
    if random_pct <= 0:
        ranked = sorted(pool_sorted, key=lambda n: (-weights.get(n, 0), n))
        return ranked[:k]
    if random_pct >= 100:
        return sorted(rng.sample(pool_sorted, k))
    chosen: List[int] = []
    candidates = pool_sorted[:]
    while len(chosen) < k and candidates:
        use_random = rng.random() < (random_pct / 100.0)
        if use_random:
            pick = rng.choice(candidates)
        else:
            total = sum(weights.get(n, 0) + 1 for n in candidates)
            r = rng.uniform(0, total)
            acc = 0.0
            pick = candidates[-1]
            for n in candidates:
                acc += weights.get(n, 0) + 1
                if acc >= r:
                    pick = n
                    break
        candidates.remove(pick)
        chosen.append(pick)
    return sorted(chosen)


def parse_blocos(text: str) -> List[int]:
    nums = [int(n) for n in re.findall(r"\d+", text or "")]
    return [n for n in nums if n > 0]


def parse_jogos_ia(text: str, k: int, max_jogos: int) -> List[List[int]]:
    jogos: List[List[int]] = []
    seen = set()
    if not text:
        return jogos

    def _add(nums: List[int]) -> None:
        if len(nums) != k:
            return
        t = tuple(nums)
        if t in seen:
            return
        seen.add(t)
        jogos.append(nums)

    raw = text.strip()
    data = None
    if raw.startswith("["):
        try:
            data = json.loads(raw)
        except Exception:
            data = None
    if isinstance(data, list):
        for item in data:
            if isinstance(item, list):
                nums = []
                for v in item:
                    try:
                        n = int(v)
                    except Exception:
                        continue
                    if 1 <= n <= 25:
                        nums.append(n)
                nums = sorted(set(nums))
                _add(nums)
                if len(jogos) >= max_jogos:
                    return jogos

    for line in raw.splitlines():
        nums = [int(n) for n in re.findall(r"\d{1,2}", line)]
        nums = [n for n in nums if 1 <= n <= 25]
        nums = sorted(set(nums))
        _add(nums)
        if len(jogos) >= max_jogos:
            return jogos

    nums_all = [int(n) for n in re.findall(r"\d{1,2}", raw)]
    nums_all = [n for n in nums_all if 1 <= n <= 25]
    for i in range(0, len(nums_all), k):
        chunk = nums_all[i:i + k]
        if len(chunk) < k:
            break
        nums = sorted(set(chunk))
        _add(nums)
        if len(jogos) >= max_jogos:
            break
    return jogos


def rep_alvos_por_k(k: int) -> Tuple[int, int]:
    low = int(round(k * 8 / 15))
    high = int(round(k * 9 / 15))
    low = max(0, min(k, low))
    high = max(0, min(k, high))
    if high <= low:
        high = min(k, low + 1)
    return low, high


def avaliar_aposta(k: int, aposta: list[int], resultado15: list[int]):
    if not (15 <= k <= 19):
        raise ValueError("k deve ser entre 15 e 19")
    res = set(resultado15)
    ap = set(aposta)
    h = len(res & ap)
    comb = lambda n, r: math.comb(n, r) if 0 <= r <= n else 0
    premio = {m: comb(h, m) * comb(k - h, 15 - m) for m in range(11, 16)}
    return {
        "k": k,
        "hits": h,
        "premios": premio,
        "acertados": sorted(res & ap),
        "faltantes": sorted(res - ap),
    }


def _corrigir_lotofacil(apostas: list[list[int]], resultado: list[int], premios_lotofacil: Optional[Dict[int, float]] = None):
    resultado_set = set(resultado)
    premios_lotofacil = premios_lotofacil or get_premios_config()
    chaves = list(range(15, 9, -1))
    counts = {k: 0 for k in chaves}
    presentes = set()
    rows = []
    for i, jogo in enumerate(apostas, start=1):
        info = avaliar_aposta(len(jogo), jogo, resultado)
        hits = info["hits"]
        acertados = info["acertados"]
        faltantes = info["faltantes"]
        premio_txt = "-"
        if hits == 15:
            premio_txt = "Parabens voce ganhou o premio maximo."
        elif hits in premios_lotofacil:
            premio_txt = _format_moeda(premios_lotofacil[hits], approx=(hits == 14))
        rows.append(
            {
                "idx": i,
                "jogo": f"{_format_nums(jogo)}  (K={len(jogo)})",
                "hits": hits,
                "premio": premio_txt,
                "acertados": _format_nums(acertados),
                "faltantes": _format_nums(faltantes),
            }
        )
        presentes.update(jogo)
        if hits in counts:
            counts[hits] += 1

    resumo = " | ".join(f"{k}: {counts[k]}" for k in chaves)
    premio_line = None
    partes = []
    total = 0.0
    for h in (11, 12, 13, 14):
        n = counts.get(h, 0)
        if n > 0:
            total_h = n * premios_lotofacil[h]
            total += total_h
            partes.append(f"{h}={n} ({_format_moeda(total_h, approx=(h == 14))})")
    if counts.get(15, 0) > 0:
        partes.append(f"15={counts[15]} (premio maximo)")
    if partes:
        premio_line = "Premios: " + " | ".join(partes)
        if total > 0:
            premio_line += f" | Total (11-14): {_format_moeda(total)}"

    ausentes = sorted(resultado_set - presentes)
    if ausentes:
        linhas = [f"Resumo: {resumo}", f"Ausentes nas apostas: {_format_nums(ausentes)}"]
    else:
        linhas = [f"Resumo: {resumo}", "Ausentes nas apostas: -"]
    if premio_line:
        linhas.append(premio_line)

    # Texto para "copiar resumo"
    copy_lines = []
    counts_copy = {h: 0 for h in range(10, 16)}
    for idx in range(len(apostas), 0, -1):
        jogo = apostas[idx - 1]
        hits = avaliar_aposta(len(jogo), jogo, resultado)["hits"]
        if 10 <= hits <= 15:
            counts_copy[hits] += 1
        copy_lines.append(f"Jogo {idx}: {hits} acertos")
    resumo_copy = []
    for h in range(10, 16):
        n = counts_copy[h]
        resumo_copy.append(f"{h} acertos= {n} {'jogo' if n == 1 else 'jogos'}")
    partes = []
    total = 0.0
    for h in (11, 12, 13, 14):
        n = counts_copy.get(h, 0)
        if n > 0:
            total_h = n * premios_lotofacil[h]
            total += total_h
            partes.append(f"{h}={n} ({_format_moeda(total_h, approx=(h == 14))})")
    if counts_copy.get(15, 0) > 0:
        partes.append(f"15={counts_copy[15]} (premio maximo)")
    if partes:
        resumo_copy.append("Premios: " + " | ".join(partes))
        if total > 0:
            resumo_copy.append(f"Total (11-14): {_format_moeda(total)}")

    copy_text = "\n".join(copy_lines + [""] + resumo_copy)
    return rows, linhas, copy_text


def _gerar_generico(
    base_sel: List[int],
    k: int,
    estrategia: str,
    n_jogos: Optional[int],
    seed: Optional[int],
) -> List[List[int]]:
    n = len(base_sel)
    if k > n:
        return []
    total = math.comb(n, k)
    max_full = 300_000
    if estrategia == "completo":
        if total > max_full:
            estrategia = "aleatorio"
        else:
            return [list(c) for c in combinations(base_sel, k)]
    rng = random.Random(seed) if seed is not None else random.Random()
    alvo = max(1, n_jogos or 100)
    vistos = set()
    jogos = []
    tentativas = 0
    max_tent = alvo * 50
    while len(jogos) < alvo and tentativas < max_tent:
        tentativas += 1
        amostra = tuple(sorted(rng.sample(base_sel, k)))
        if amostra in vistos:
            continue
        vistos.add(amostra)
        jogos.append(list(amostra))
    return jogos


def gerar_fechamento(
    base_sel: List[int],
    tipo: str,
    k: int,
    estrategia: str,
    n_jogos: Optional[int],
    seed: Optional[int],
    soma_min: int,
    soma_max: int,
    seq_max: int,
    pares_min: int,
    pares_max: int,
    dist_min: int,
    usar_hist: bool,
    hist_max: int,
    usar_ultimo: bool,
    ultimo_max: int,
) -> Tuple[List[Dict[str, Any]], List[List[int]], str]:
    req_map = {"18-15": 18, "19-15": 19, "20-15": 20, "21-15": 21, "23-15": 23}
    if tipo not in req_map:
        return [], [], "Tipo invalido."
    if len(base_sel) != req_map[tipo]:
        return [], [], f"Selecione exatamente {req_map[tipo]} dezenas."
    if k < 15 or k > 20:
        return [], [], "K invalido."
    if k == 15:
        if tipo == "18-15":
            jogos = fechamento_18_para_15(base_sel, n_jogos, estrategia, seed)
        elif tipo == "19-15":
            jogos = fechamento_19_para_15(base_sel, n_jogos, estrategia, seed)
        elif tipo == "20-15":
            jogos = fechamento_20_para_15(base_sel, n_jogos, estrategia, seed)
        elif tipo == "21-15":
            jogos = fechamento_21_para_15(base_sel, n_jogos, estrategia, seed)
        else:
            jogos = fechamento_23_para_15(base_sel, n_jogos, estrategia, seed)
    else:
        jogos = _gerar_generico(base_sel, k, estrategia, n_jogos, seed)

    jogos_filtrados = aplica_filtros_basicos(
        jogos,
        soma_min=soma_min,
        soma_max=soma_max,
        seq_max=seq_max,
        pares_min=pares_min,
        pares_max=pares_max,
    )
    if usar_hist:
        concursos = obter_concursos(DB_PATH)
        if concursos:
            jogos_filtrados = filtro_historico(jogos_filtrados, max_acertos=hist_max, concursos=concursos)
    if usar_ultimo:
        concursos = obter_concursos(DB_PATH)
        if concursos:
            jogos_filtrados = filtro_ultimo(jogos_filtrados, max_repetidos=ultimo_max, ultimo=concursos[-1])
    if dist_min > 0:
        jogos_filtrados = jogos_com_distancia_minima(jogos_filtrados, dist_min)

    rows: List[Dict[str, Any]] = []
    for i, j in enumerate(jogos_filtrados, start=1):
        rows.append(
            {
                "idx": i,
                "dezenas": to_line(j),
                "soma": sum(j),
                "pares": count_even(j),
                "seq_max": longest_run(j),
            }
        )
    return rows, jogos_filtrados, ""


def gerar_inteligente_base(
    concursos: List[List[int]],
    alvo: int,
    k: int,
    titulo: str,
    render: bool = False,
    bloco_tamanhos: Optional[List[int]] = None,
    trocar_blocos: bool = True,
    troca_n: int = 3,
    fixas: Optional[List[int]] = None,
    extra_analise: bool = False,
) -> Tuple[List[str], List[str], List[List[int]], float, str]:
    if not concursos:
        return [], [], [], 0.0, "Atualize o banco pela API antes de gerar."

    janela_stats = min(40, len(concursos))
    if janela_stats > 0:
        evens_list = [count_even(c) for c in concursos[-janela_stats:]]
        sums_list = [sum(c) for c in concursos[-janela_stats:]]
        ev_min = min(evens_list)
        ev_max = max(evens_list)
        ev_avg = sum(evens_list) / len(evens_list)
        sum_min_window = min(sums_list)
        sum_max_window = max(sums_list)
        sum_avg = sum(sums_list) / len(sums_list)
        scale = k / 15.0
        min_pares = max(0, int(math.floor(ev_min * scale)))
        max_pares = min(k, int(math.ceil(ev_max * scale)))
        min_soma = int(round(sum_min_window * scale))
        max_soma = int(round(sum_max_window * scale))
        avg_pares = ev_avg * scale
        avg_soma = sum_avg * scale
    else:
        min_pares = math.floor(k * 0.4)
        max_pares = math.ceil(k * 0.6)
        min_soma = int(round(180 * k / 15))
        max_soma = int(round(220 * k / 15))
        avg_pares = k / 2.0
        avg_soma = 200 * k / 15
    if k == 15:
        max_seq_limit = 6
        seq_weights = {"g55": 0.55, "g35": 0.35, "g10": 0.10}
    else:
        max_seq_limit = 4
        seq_weights = {3: 0.68, 4: 0.32}
    max_seq = max_seq_limit
    rep_weights = {}
    min_rep_base = 7
    max_rep_cap = min(10, int(round(k * 0.6)))
    max_hist_hit = 13
    troca_n = max(1, min(6, int(troca_n)))
    fixas_list = sorted({n for n in (fixas or []) if 1 <= n <= 25})
    if fixas_list and len(fixas_list) > k:
        return [], [], [], 0.0, "Fixas maior que o total de dezenas."
    if fixas_list and longest_run(fixas_list) > max_seq_limit:
        return [], [], [], 0.0, f"Fixas com sequencia maior que {max_seq_limit}. Ajuste as fixas."
    fixas_set = set(fixas_list)
    blocos = [b for b in (bloco_tamanhos or []) if b > 0]
    if blocos:
        alvo = sum(blocos)
    else:
        restante = alvo
        while restante > 0:
            bloco = min(15, restante)
            blocos.append(bloco)
            restante -= bloco

    max_blocos = 10
    bloco_warn = ""
    if len(blocos) > max_blocos:
        excesso = sum(blocos[max_blocos - 1 :])
        blocos = blocos[: max_blocos - 1] + [excesso]
        alvo = sum(blocos)
        bloco_warn = f"Limite de blocos {max_blocos}: excedente somado no ultimo bloco."

    janela = min(7, len(concursos))
    freq = {n: 0 for n in range(1, 26)}
    soma_janela = 0
    for dezenas in concursos[-janela:]:
        soma_janela += sum(dezenas)
        for n in dezenas:
            freq[n] += 1
    soma_media = soma_janela / janela if janela > 0 else 0.0
    rep_dist = {}
    if len(concursos) >= 2:
        last_pairs = min(40, len(concursos) - 1)
        start_idx = len(concursos) - 1 - last_pairs
        for i in range(start_idx, len(concursos) - 1):
            rep = len(set(concursos[i]) & set(concursos[i + 1]))
            rep_dist[rep] = rep_dist.get(rep, 0) + 1
    if rep_dist:
        total_pairs = sum(rep_dist.values())
        rep_weights = {r: rep_dist[r] / total_pairs for r in sorted(rep_dist)}
        min_rep_base = min(rep_dist)
        max_rep_cap = min(max(rep_dist), k)
    else:
        rep_weights = {7: 0.23, 8: 0.33, 9: 0.33, 10: 0.11}
        min_rep_base = 7
        max_rep_cap = min(10, int(round(k * 0.6)))
    if k == 15:
        rep_cap = 9
        rep_weights = {r: w for r, w in rep_weights.items() if r <= rep_cap}
        if not rep_weights:
            rep_weights = {rep_cap: 1.0}
        else:
            total_pairs = sum(rep_weights.values())
            rep_weights = {r: w / total_pairs for r, w in rep_weights.items()}
        min_rep_base = min(min_rep_base, rep_cap)
        max_rep_cap = min(max_rep_cap, rep_cap)
    rep_keys = sorted(rep_weights)

    hot = sorted(freq, key=lambda n: (-freq[n], n))
    cold = sorted(freq, key=lambda n: (freq[n], n))
    hot_qtd, cold_qtd = 7, 7
    top_hot_set = set(hot[:hot_qtd])
    cold_set_base = set(cold[:cold_qtd])
    neut_set_base = set(range(1, 26)) - top_hot_set - cold_set_base

    def _intercalar(nums: List[int]) -> List[int]:
        out = []
        i, j = 0, len(nums) - 1
        while i <= j:
            out.append(nums[i])
            if i != j:
                out.append(nums[j])
            i += 1
            j -= 1
        return out

    hot_intercalado = _intercalar(hot[:hot_qtd])
    base_target = 19
    base = list(dict.fromkeys(hot[:hot_qtd] + cold[:cold_qtd]))

    med_freq = sorted(freq.values())[len(freq) // 2]
    neutros = [n for n in range(1, 26) if n not in base]
    neutros.sort(key=lambda n: (abs(freq[n] - med_freq), n))
    for n in neutros:
        if len(base) >= base_target:
            break
        base.append(n)
    for n in range(1, 26):
        if len(base) >= base_target:
            break
        if n not in base:
            base.append(n)
    base = sorted(base)

    def _inject_fixas(base_list: List[int]) -> List[int]:
        if not fixas_set:
            return base_list
        base_set = set(base_list)
        missing = [n for n in fixas_list if n not in base_set]
        if missing:
            base_set.update(missing)
        if len(base_set) > base_target:
            removable = [n for n in base_set if n not in fixas_set]
            removable.sort(key=lambda n: (freq[n], n))
            while len(base_set) > base_target and removable:
                base_set.remove(removable.pop(0))
        return sorted(base_set)

    base = _inject_fixas(base)

    if k > len(base):
        return [], [], [], 0.0, f"K={k} maior que a base ({len(base)}). Ajuste para <= {len(base)}."

    ultimo = set(concursos[-1])
    hist_masks = []
    for c in concursos:
        mask = 0
        for n in c:
            mask |= 1 << (n - 1)
        hist_masks.append(mask)
    hist_seen = {frozenset(c) for c in concursos}
    janela_curta = min(7, len(concursos))
    short_seen = set()
    for c in concursos[-janela_curta:]:
        short_seen.update(c)
    faltantes_curta = {n for n in range(1, 26) if n not in short_seen}
    alvo_faltantes = int(round(alvo * 0.40)) if faltantes_curta else 0
    total_outside = max(0, 25 - len(ultimo))
    min_rep = max(min_rep_base, k - total_outside)
    max_rep = max(min_rep, max_rep_cap)

    def _ajustar_base_repeticao(base_list: List[int]) -> List[int]:
        base_set = set(base_list)
        outside = [n for n in base_list if n not in ultimo]
        need_outside = max(0, k - min_rep)
        if len(outside) >= need_outside:
            return base_list
        pool_outside = [n for n in range(1, 26) if n not in base_set and n not in ultimo]
        pool_outside.sort(key=lambda n: (-freq[n], n))
        removable = sorted([n for n in base_list if n in ultimo and n not in fixas_set], key=lambda n: (freq[n], n))
        while len(outside) < need_outside and pool_outside and removable:
            out = removable.pop(0)
            inn = pool_outside.pop(0)
            base_set.remove(out)
            base_set.add(inn)
            outside.append(inn)
        return sorted(base_set)

    base = _ajustar_base_repeticao(base)

    def _ajustar_base_faltantes(base_list: List[int], need: int) -> List[int]:
        if need <= 0:
            return base_list
        base_set = set(base_list)
        faltantes_na_base = [n for n in base_list if n in faltantes_curta]
        if len(faltantes_na_base) >= need:
            return base_list
        pool = [n for n in faltantes_curta if n not in base_set]
        pool.sort(key=lambda n: (-freq[n], n))
        removable = [n for n in base_list if n not in faltantes_curta and n not in fixas_set]
        removable.sort(key=lambda n: (freq[n], n))
        while len(faltantes_na_base) < need and pool and removable:
            out = removable.pop(0)
            inn = pool.pop(0)
            base_set.remove(out)
            base_set.add(inn)
            faltantes_na_base.append(inn)
        return sorted(base_set)

    if faltantes_curta:
        base = _ajustar_base_faltantes(base, min(4, len(faltantes_curta)))

    def _build_base_alternada(base_list: List[int]) -> Tuple[List[int], List[int], List[int]]:
        base_set = set(base_list)
        low_in = sorted([n for n in base_list if n not in fixas_set], key=lambda n: (freq[n], n))
        out_candidates = [n for n in range(1, 26) if n not in base_set]
        out_pool = [n for n in out_candidates if freq[n] > 0] or out_candidates
        out_sorted = sorted(out_pool, key=lambda n: (-freq[n], n))
        swaps = min(troca_n, len(out_sorted), len(low_in))
        removed = low_in[:swaps]
        added = out_sorted[:swaps]
        for i in range(swaps):
            base_set.remove(low_in[i])
            base_set.add(out_sorted[i])
        return sorted(base_set), removed, added

    def _calc_targets(total: int, weights: Dict[Any, float]) -> Dict[Any, int]:
        raw = {r: total * w for r, w in weights.items()}
        base_counts = {r: int(math.floor(v)) for r, v in raw.items()}
        rest = total - sum(base_counts.values())
        if rest > 0:
            fracs = sorted(((raw[r] - base_counts[r], r) for r in base_counts), reverse=True)
            for i in range(rest):
                base_counts[fracs[i % len(fracs)][1]] += 1
        return base_counts

    def _rep_counts(cands: List[Tuple[float, Tuple[int, ...], int, int, int, int, int, int, int]]) -> Dict[int, int]:
        counts = {r: 0 for r in rep_keys}
        for _, _, rep, _, _, _, _, _, _ in cands:
            if rep in counts:
                counts[rep] += 1
        return counts

    def _seq_counts(cands: List[Tuple[float, Tuple[int, ...], int, int, int, int, int, int, int]]) -> Dict[Any, int]:
        counts = {key: 0 for key in seq_weights}
        if k == 15:
            for _, _, _, _, _, _, seq3, max_run, _ in cands:
                for grupo in grupos_seq15(seq3, max_run):
                    if grupo in counts:
                        counts[grupo] += 1
        else:
            for _, _, _, _, _, _, _, max_run, _ in cands:
                grupo = 3 if max_run <= 3 else 4
                counts[grupo] += 1
        return counts

    def _ajustar_alvos(alvos: Dict[int, int], disponiveis: Dict[int, int], weights: Dict[int, float]) -> Dict[int, int]:
        deficit = 0
        for r in list(alvos.keys()):
            if alvos[r] > disponiveis.get(r, 0):
                deficit += alvos[r] - disponiveis.get(r, 0)
                alvos[r] = disponiveis.get(r, 0)
        if deficit <= 0:
            return alvos
        reps = [r for r in alvos if disponiveis.get(r, 0) > alvos[r]]
        while deficit > 0 and reps:
            reps_sorted = sorted(reps, key=lambda r: (-weights.get(r, 0), r))
            changed = False
            for r in reps_sorted:
                if deficit <= 0:
                    break
                if disponiveis.get(r, 0) > alvos[r]:
                    alvos[r] += 1
                    deficit -= 1
                    changed = True
            if not changed:
                break
        return alvos

    def _coverage(counts: Dict[int, int], targets: Dict[int, int]) -> int:
        return sum(min(counts.get(r, 0), targets.get(r, 0)) for r in targets)

    def _build_candidates(base_list: List[int]):
        base_list = sorted(base_list)
        base_set = set(base_list)
        base_evens = count_even(base_list)
        base_odds = len(base_list) - base_evens

        min_pares_possible = max(0, k - base_odds)
        max_pares_possible = min(k, base_evens)
        cur_min_pares = max(min_pares, min_pares_possible)
        cur_max_pares = min(max_pares, max_pares_possible)
        if cur_min_pares > cur_max_pares:
            cur_min_pares, cur_max_pares = min_pares_possible, max_pares_possible

        min_soma_possible = sum(base_list[:k])
        max_soma_possible = sum(base_list[-k:])
        cur_min_soma = max(min_soma, min_soma_possible)
        cur_max_soma = min(max_soma, max_soma_possible)
        if cur_min_soma > cur_max_soma:
            cur_min_soma, cur_max_soma = min_soma_possible, max_soma_possible

        base_rep_max = len(base_set & ultimo)
        min_rep_possible = max(0, k - (len(base_list) - base_rep_max))
        max_rep_possible = min(k, base_rep_max)
        cur_min_rep = max(min_rep, min_rep_possible)
        cur_max_rep = min(max_rep, max_rep_possible)
        if cur_min_rep > cur_max_rep:
            cur_min_rep, cur_max_rep = min_rep_possible, max_rep_possible
        if cur_min_rep > cur_max_rep:
            cur_min_rep, cur_max_rep = 0, k

        total = 0
        pass_pares = 0
        pass_seq = 0
        pass_rep = 0
        pass_soma = 0
        pass_hist = 0

        def _pontuar(comb: Tuple[int, ...]):
            nonlocal pass_pares, pass_seq, pass_rep, pass_soma, pass_hist
            if fixas_set and not fixas_set.issubset(comb):
                return None
            pares = count_even(comb)
            if pares < cur_min_pares or pares > cur_max_pares:
                return None
            pass_pares += 1
            seq3, max_run = contar_sequencias(comb)
            if k == 15:
                if not grupos_seq15(seq3, max_run):
                    return None
            else:
                if max_run > max_seq_limit:
                    return None
            pass_seq += 1
            rep = len(set(comb) & ultimo)
            if k == 15 and rep > 9:
                return None
            if rep < cur_min_rep or rep > cur_max_rep:
                return None
            pass_rep += 1
            soma = sum(comb)
            if soma < cur_min_soma or soma > cur_max_soma:
                return None
            pass_soma += 1

            mask = 0
            for n in comb:
                mask |= 1 << (n - 1)
            max_hit = 0
            for hm in hist_masks:
                hit = (mask & hm).bit_count()
                if hit > max_hit:
                    max_hit = hit
                    if max_hit > max_hist_hit:
                        break
            if max_hit > max_hist_hit:
                return None
            pass_hist += 1

            peso_rep = {7: 0.25, 8: 0.60, 9: 0.30, 10: -0.20}.get(rep, -1.0)
            score = peso_rep
            score += -abs(pares - avg_pares) * 0.20
            score += -abs(soma - avg_soma) / 60.0
            score += 0.25 if max_hit <= 11 else -0.10
            score += -0.15 if frozenset(comb) in hist_seen else 0.10
            faltantes_hit = len(set(comb) & faltantes_curta) if faltantes_curta else 0
            score += faltantes_hit * 0.06
            return score, rep, soma, pares, max_hit, seq3, max_run, faltantes_hit

        candidatos_local = []
        for comb in combinations(base_list, k):
            total += 1
            res = _pontuar(comb)
            if res is None:
                continue
            score, rep, soma, pares, max_hit, seq3, max_run, faltantes_hit = res
            candidatos_local.append((score, comb, rep, soma, pares, max_hit, seq3, max_run, faltantes_hit))

        stats = {
            "total": total,
            "pass_pares": pass_pares,
            "pass_seq": pass_seq,
            "pass_rep": pass_rep,
            "pass_soma": pass_soma,
            "pass_hist": pass_hist,
            "min_pares": cur_min_pares,
            "max_pares": cur_max_pares,
            "min_rep": cur_min_rep,
            "max_rep": cur_max_rep,
            "min_soma": cur_min_soma,
            "max_soma": cur_max_soma,
            "base_evens": base_evens,
            "base_rep_max": base_rep_max,
        }
        return candidatos_local, stats

    def _gerar_com_base(base_list: List[int], alvo_local: int, allow_swap: bool = True):
        if alvo_local <= 0:
            return None, ""

        candidatos, stats = _build_candidates(base_list)
        swap_info = None

        rep_targets_desired = _calc_targets(alvo_local, rep_weights)
        seq_targets_desired = _calc_targets(alvo_local, seq_weights)
        rep_counts = _rep_counts(candidatos)
        seq_counts = _seq_counts(candidatos)
        need_swap = (
            not candidatos
            or len(candidatos) < alvo_local
            or any(rep_counts[r] < rep_targets_desired[r] for r in rep_targets_desired)
            or any(seq_counts[r] < seq_targets_desired[r] for r in seq_targets_desired)
        )

        if need_swap and allow_swap:
            base_set = set(base_list)
            pool = [n for n in range(1, 26) if n not in base_set]
            best = None
            best_score = None
            for out in base_list:
                if out in fixas_set:
                    continue
                for inn in pool:
                    new_base = sorted((base_set - {out}) | {inn})
                    cand, st = _build_candidates(new_base)
                    if cand:
                        counts = _rep_counts(cand)
                        seq_counts_local = _seq_counts(cand)
                        score = (
                            _coverage(counts, rep_targets_desired) + _coverage(seq_counts_local, seq_targets_desired),
                            len(cand),
                        )
                        if best is None or score > best_score:
                            best = (cand, st, new_base, (out, inn), counts, seq_counts_local, score)
                            best_score = score
                        if best_score[0] >= alvo_local and best_score[1] >= alvo_local:
                            break
                if best_score is not None and best_score[0] >= alvo_local and best_score[1] >= alvo_local:
                    break
            if best is not None:
                candidatos, stats, base_list, swap_info, rep_counts, seq_counts, _ = best

        if not candidatos:
            msg = (
                "Nenhum jogo passou pelos filtros inteligentes.\n"
                f"Total: {stats['total']}\n"
                f"Pares {stats['min_pares']}-{stats['max_pares']}: {stats['pass_pares']}\n"
                f"Seq max {max_seq}: {stats['pass_seq']}\n"
                f"Rep {stats['min_rep']}-{stats['max_rep']}: {stats['pass_rep']}\n"
                f"Soma {stats['min_soma']}-{stats['max_soma']}: {stats['pass_soma']}\n"
                f"Hist max {max_hist_hit}: {stats['pass_hist']}\n"
                f"Base evens: {stats['base_evens']}/{len(base_list)} | Base x ultimo: {stats['base_rep_max']}/{len(ultimo)}"
            )
            return None, msg

        candidatos.sort(key=lambda t: t[0], reverse=True)

        def _dist(a: Tuple[int, ...], b: Tuple[int, ...]) -> int:
            return len(set(a) ^ set(b))

        alvo_local = min(alvo_local, len(candidatos))
        rep_targets = _calc_targets(alvo_local, rep_weights)
        seq_targets = _calc_targets(alvo_local, seq_weights)
        rep_counts = _rep_counts(candidatos)
        seq_counts = _seq_counts(candidatos)
        rep_targets = _ajustar_alvos(rep_targets, rep_counts, rep_weights)
        seq_targets = _ajustar_alvos(seq_targets, seq_counts, seq_weights)
        faltantes_disp = sum(1 for _, _, _, _, _, _, _, _, faltantes_hit in candidatos if faltantes_hit > 0)
        alvo_faltantes_local = int(round(alvo_local * 0.40)) if faltantes_curta else 0
        if alvo_faltantes_local > 0:
            alvo_faltantes_local = min(alvo_faltantes_local, faltantes_disp)
        hot_quota = max(1, int(math.ceil(alvo_local * 0.5))) if top_hot_set else 0
        grupo_dist = {2: 2, 3: 6, 4: 9, 5: 10, 6: 2}
        grupo_total = sum(grupo_dist.values())
        grupo_weights = {key: val / grupo_total for key, val in grupo_dist.items()}

        def _grupo_counts(cands, grupo_set):
            counts = {2: 0, 3: 0, 4: 0, 5: 0, 6: 0}
            for _, comb, *_ in cands:
                h = len(set(comb) & grupo_set)
                if h in counts:
                    counts[h] += 1
            return counts

        hot_counts = _grupo_counts(candidatos, top_hot_set) if top_hot_set else {2: 0, 3: 0, 4: 0, 5: 0, 6: 0}
        cold_counts = _grupo_counts(candidatos, cold_set_base)
        neut_counts = _grupo_counts(candidatos, neut_set_base)
        hot_targets = _ajustar_alvos(_calc_targets(alvo_local, grupo_weights), hot_counts, grupo_weights) if top_hot_set else {}
        cold_targets = _ajustar_alvos(_calc_targets(alvo_local, grupo_weights), cold_counts, grupo_weights)
        neut_targets = _ajustar_alvos(_calc_targets(alvo_local, grupo_weights), neut_counts, grupo_weights)

        selecionados: List[Tuple[int, ...]] = []
        metadados: List[Tuple[int, int, int]] = []
        rep_sel = {r: 0 for r in rep_keys}
        seq_sel = {g: 0 for g in seq_targets}
        faltantes_sel = 0
        hot_sel_counts = {n: 0 for n in top_hot_set}
        hot_grp_sel = {2: 0, 3: 0, 4: 0, 5: 0, 6: 0}
        cold_grp_sel = {2: 0, 3: 0, 4: 0, 5: 0, 6: 0}
        neut_grp_sel = {2: 0, 3: 0, 4: 0, 5: 0, 6: 0}
        k_local = k

        def _pick_seq_group(groups: List[str]) -> Optional[str]:
            avail = [g for g in groups if seq_sel.get(g, 0) < seq_targets.get(g, 0)]
            if not avail:
                return None
            if "g55" in avail:
                return "g55"
            return max(avail, key=lambda g: seq_targets[g] - seq_sel[g])

        def _selecionar(
            min_dist: int,
            enforce_rep: bool = True,
            enforce_seq: bool = True,
            enforce_faltantes: bool = True,
            enforce_hot: bool = True,
            enforce_grupos: bool = True,
        ):
            nonlocal faltantes_sel
            for _, comb, rep, soma, pares, _, seq3, max_run, faltantes_hit in candidatos:
                if len(selecionados) >= alvo_local:
                    break
                if comb in selecionados:
                    continue
                if enforce_rep and rep_targets.get(rep, 0) > 0 and rep_sel.get(rep, 0) >= rep_targets.get(rep, 0):
                    continue
                if k_local == 15:
                    seq_groups = grupos_seq15(seq3, max_run)
                    if not seq_groups:
                        continue
                    if enforce_seq:
                        seq_group = _pick_seq_group(seq_groups)
                        if seq_group is None:
                            continue
                    else:
                        seq_group = _pick_seq_group(seq_groups)
                        if seq_group is None:
                            seq_group = "g55" if "g55" in seq_groups else seq_groups[0]
                else:
                    seq_group = 3 if max_run <= 3 else 4
                    if enforce_seq and seq_sel.get(seq_group, 0) >= seq_targets.get(seq_group, 0):
                        continue
                if enforce_faltantes and alvo_faltantes_local > 0 and faltantes_sel < alvo_faltantes_local and faltantes_hit == 0:
                    continue
                if enforce_hot and top_hot_set:
                    hot_in = set(comb) & top_hot_set
                    if any(hot_sel_counts[n] >= hot_quota for n in hot_in):
                        continue
                if enforce_grupos:
                    hot_hits = len(set(comb) & top_hot_set) if top_hot_set else 0
                    cold_hits = len(set(comb) & cold_set_base)
                    neut_hits = len(set(comb) & neut_set_base)
                    if hot_hits in hot_targets and hot_grp_sel[hot_hits] >= hot_targets.get(hot_hits, 0):
                        continue
                    if cold_hits in cold_targets and cold_grp_sel[cold_hits] >= cold_targets.get(cold_hits, 0):
                        continue
                    if neut_hits in neut_targets and neut_grp_sel[neut_hits] >= neut_targets.get(neut_hits, 0):
                        continue
                if all(_dist(comb, sel) >= min_dist for sel in selecionados):
                    selecionados.append(comb)
                    metadados.append((rep, soma, pares))
                    rep_sel[rep] = rep_sel.get(rep, 0) + 1
                    seq_sel[seq_group] = seq_sel.get(seq_group, 0) + 1
                    if faltantes_hit > 0:
                        faltantes_sel += 1
                    if top_hot_set:
                        for n in (set(comb) & top_hot_set):
                            hot_sel_counts[n] += 1
                    if enforce_grupos:
                        if hot_hits in hot_grp_sel:
                            hot_grp_sel[hot_hits] += 1
                        if cold_hits in cold_grp_sel:
                            cold_grp_sel[cold_hits] += 1
                        if neut_hits in neut_grp_sel:
                            neut_grp_sel[neut_hits] += 1

        _selecionar(5)
        if len(selecionados) < alvo_local:
            _selecionar(4)
        if len(selecionados) < alvo_local:
            _selecionar(0)
        if len(selecionados) < alvo_local:
            _selecionar(0, enforce_rep=True, enforce_seq=False, enforce_faltantes=True)
        if len(selecionados) < alvo_local:
            _selecionar(0, enforce_rep=False, enforce_seq=False, enforce_faltantes=True)
        if len(selecionados) < alvo_local:
            _selecionar(0, enforce_rep=False, enforce_seq=False, enforce_faltantes=False, enforce_hot=False, enforce_grupos=False)

        return {
            "base": base_list,
            "selecionados": selecionados,
            "metadados": metadados,
            "stats": stats,
            "rep_targets": rep_targets,
            "seq_targets": seq_targets,
            "swap_info": swap_info,
            "alvo": alvo_local,
            "alvo_faltantes": alvo_faltantes_local,
        }, ""

    resultados = []
    base_atual = base
    for bloco_idx, bloco_alvo in enumerate(blocos):
        swap_out = []
        swap_in = []
        if bloco_idx > 0 and trocar_blocos and len(base_atual) == base_target:
            base_atual, swap_out, swap_in = _build_base_alternada(base_atual)
        res, msg = _gerar_com_base(base_atual, bloco_alvo, allow_swap=(bloco_idx == 0))
        if msg:
            return [], [], [], 0.0, msg
        if res:
            if swap_out and swap_in:
                res["swap_nums"] = (swap_out, swap_in)
            resultados.append(res)
            base_atual = res["base"]

    selecionados_all: List[Tuple[int, ...]] = []
    metadados_all: List[Tuple[int, int, int]] = []
    for res in resultados:
        selecionados_all.extend(res["selecionados"])
        metadados_all.extend(res["metadados"])

    jogos = [list(j) for j in selecionados_all]

    extra_lines: List[str] = []
    if extra_analise and jogos:
        hist_masks = []
        for c in concursos:
            mask = 0
            for n in c:
                mask |= 1 << (n - 1)
            hist_masks.append(mask)

        sem_mais_13 = 0
        for jogo in jogos:
            mask = 0
            for n in jogo:
                mask |= 1 << (n - 1)
            max_hit = 0
            for hm in hist_masks:
                h = (mask & hm).bit_count()
                if h > max_hit:
                    max_hit = h
                if max_hit > 13:
                    break
            if max_hit <= 13:
                sem_mais_13 += 1

        hot_set = set(hot[:hot_qtd])
        cold_set = set(cold[:cold_qtd])

        def _score_prob(jogo: List[int]) -> float:
            js = set(jogo)
            score = sum(freq[n] for n in js) / max(1, janela)
            pares = count_even(js)
            score -= abs(pares - (k / 2.0)) * 0.10
            score -= abs(sum(js) - soma_media) / 100.0 if janela > 0 else 0.0
            score += 0.20 * len(js & hot_set)
            score -= 0.10 * len(js & cold_set)
            return score

        top_n = min(10, len(jogos))
        jogos_rank = sorted(
            ((i + 1, jogo, _score_prob(jogo)) for i, jogo in enumerate(jogos)),
            key=lambda x: x[2],
            reverse=True,
        )[:top_n]

        extra_lines.append(f"Jogos sem >13 acertos no historico: {sem_mais_13} de {len(jogos)}")
        extra_lines.append(f"Ranking prob (recentes, janela {janela}):")
        for idx, jogo, score in jogos_rank:
            extra_lines.append(
                f"{idx:>3}: " + " ".join(f"{n:02d}" for n in jogo) + f"  | Score: {score:.3f}"
            )

    linhas = []
    for i, (jogo, meta) in enumerate(zip(selecionados_all, metadados_all), 1):
        rep, soma, pares = meta
        linhas.append(
            f"{i:>3}: " + " ".join(f"{n:02d}" for n in jogo) +
            f"  | Rep.c/ultimo: {rep}  | Pares: {pares}  | Soma: {soma}"
        )

    header = []
    if resultados:
        for i, res in enumerate(resultados, 1):
            base_i = res["base"]
            header.append(
                f"Base inteligente {i} ({len(base_i)} dezenas, {res['alvo']} jogos, janela {janela}): " +
                " ".join(f"{n:02d}" for n in base_i)
            )
            if i > 1:
                swap_nums = res.get("swap_nums")
                if swap_nums:
                    diff_out, diff_in = swap_nums
                    header.append(
                        f"Troca numeros (bloco {i}): saiu " +
                        " ".join(f"{n:02d}" for n in diff_out) +
                        " entrou " +
                        " ".join(f"{n:02d}" for n in diff_in) +
                        f" | trocas: {len(diff_in)}"
                    )
                else:
                    base_prev = resultados[i - 2]["base"]
                    diff_out = sorted(set(base_prev) - set(base_i))
                    diff_in = sorted(set(base_i) - set(base_prev))
                    if diff_out and diff_in:
                        header.append(
                            f"Troca base (bloco {i}): saiu " +
                            " ".join(f"{n:02d}" for n in diff_out) +
                            " entrou " +
                            " ".join(f"{n:02d}" for n in diff_in) +
                            f" | trocas: {len(diff_in)}"
                        )

    rep_pct = [f"{int(round(rep_weights[r] * 100))}%" for r in rep_keys]
    header.extend([
        "Hot: " + " ".join(f"{n:02d}" for n in hot_intercalado) +
        "  | Frios: " + " ".join(f"{n:02d}" for n in cold[:cold_qtd]),
        "Repetidos alvo (" + "/".join(str(r) for r in rep_keys) + "): " + "/".join(rep_pct),
        "Blocos: " + ", ".join(str(b) for b in blocos) +
        f" (total {alvo}) | Trocar base: {'sim' if trocar_blocos else 'nao'} | Troca: {troca_n}",
    ])
    header.append("Distribuicao grupos (2-6): 2/3/4/5/6 = 2/6/9/10/2")
    if top_hot_set:
        header.append("Reducao top quentes (ultimos 7): limite ~50% por numero")
    if fixas_list:
        header.append("Fixas: " + " ".join(f"{n:02d}" for n in fixas_list))
    if bloco_warn:
        header.append(bloco_warn)

    if resultados:
        for i, res in enumerate(resultados, 1):
            rep_line = " ".join(f"{r}={res['rep_targets'].get(r, 0)}" for r in rep_keys)
            header.append(f"Distribuicao alvo bloco{i}: {rep_line}")
            if k == 15:
                header.append(
                    f"Distribuicao seq bloco{i}: "
                    f"3={res['seq_targets'].get('g55', 0)} "
                    f"4={res['seq_targets'].get('g35', 0)} "
                    f"5-6={res['seq_targets'].get('g10', 0)}"
                )
            else:
                header.append(
                    f"Distribuicao seq bloco{i}: 3={res['seq_targets'].get(3, 0)} "
                    f"4={res['seq_targets'].get(4, 0)}"
                )
            header.append(f"Faltantes janela 7 bloco{i}: {res['alvo_faltantes']} jogos")
            if i == 1 and res.get("swap_info"):
                out, inn = res["swap_info"]
                header.append(f"Base 1 ajustada: saiu {out:02d} entrou {inn:02d}")

    if extra_lines:
        header.extend(extra_lines)

    if resultados:
        stats1 = resultados[0]["stats"]
        header.extend([
            f"K={k}  | alvo={alvo} jogos  | dist minima 4-5  | hist max {max_hist_hit} acertos",
            f"Filtros: pares {stats1['min_pares']}-{stats1['max_pares']} | seq max {max_seq} | rep {stats1['min_rep']}-{stats1['max_rep']} | soma {stats1['min_soma']}-{stats1['max_soma']}"
        ])

    custo = calcular_custo(len(selecionados_all), k)
    return header, linhas, jogos, custo, ""


def fixas_calcular_stats(concursos_ids: List[Tuple[int, List[int]]], janela: int) -> Tuple[Dict[int, int], Dict[int, int], Dict[int, int]]:
    if not concursos_ids:
        return {}, {}, {}
    concursos_nums = [nums for _, nums in concursos_ids]
    janela = min(max(1, janela), len(concursos_nums))
    freq_total = {n: 0 for n in range(1, 26)}
    freq_janela = {n: 0 for n in range(1, 26)}
    atraso = {n: None for n in range(1, 26)}
    for nums in concursos_nums:
        for n in nums:
            freq_total[n] += 1
    for nums in concursos_nums[-janela:]:
        for n in nums:
            freq_janela[n] += 1
    for dist, nums in enumerate(reversed(concursos_nums)):
        for n in nums:
            if atraso[n] is None:
                atraso[n] = dist
    atraso = {n: (atraso[n] if atraso[n] is not None else len(concursos_nums)) for n in atraso}
    return freq_total, freq_janela, atraso


def fixas_rank_candidatos(
    concursos_ids: List[Tuple[int, List[int]]],
    janela: int,
) -> Tuple[Optional[List[int]], Optional[List[int]], Optional[List[int]], Dict[int, int], Dict[int, int]]:
    if not concursos_ids:
        return None, None, None, {}, {}
    concursos_nums = [nums for _, nums in concursos_ids]
    ultimo = list(concursos_nums[-1])
    sorteadas = sorted(ultimo)
    nao = [n for n in range(1, 26) if n not in sorteadas]
    freq_total, freq_janela, atraso = fixas_calcular_stats(concursos_ids, janela)
    hot = sorted(freq_janela, key=lambda n: (-freq_janela.get(n, 0), n))[:7]
    cold = sorted(freq_janela, key=lambda n: (freq_janela.get(n, 0), n))[:7]
    hot_set = set(hot)
    cold_set = set(cold)
    neut_set = set(range(1, 26)) - hot_set - cold_set

    def _class_score(n: int) -> int:
        if n in cold_set:
            return 3
        if n in neut_set:
            return 2
        return 1

    def _score(n: int):
        class_score = _class_score(n)
        return (-class_score, freq_janela.get(n, 0), -atraso.get(n, 0), n)

    rank_s = sorted(sorteadas, key=_score)
    rank_n = sorted(nao, key=_score)
    return sorteadas, rank_s, rank_n, freq_janela, atraso


def fixas_build_batch(
    idx: int,
    rank_s: List[int],
    rank_n: List[int],
    fix_s_fixed: Optional[List[int]] = None,
    fix_n_fixed: Optional[List[int]] = None,
    fix_total: int = 8,
    s_offset: int = 0,
    n_offset: int = 0,
) -> Tuple[List[List[int]], Dict[str, List[int]]]:
    def _pick_cycle(lst: List[int], count: int, offset: int, avoid: Optional[set] = None):
        out = []
        avoid = avoid or set()
        for i in range(count):
            cand = lst[(offset + i) % len(lst)]
            if cand in avoid:
                continue
            out.append(cand)
            if len(out) >= count:
                break
        return out

    def _rotate(lst: List[int], offset: int):
        if not lst:
            return lst
        off = offset % len(lst)
        return lst[off:] + lst[:off] if off else lst

    fix_total = max(1, min(fix_total, len(rank_s)))
    fix_s = sorted(set(fix_s_fixed or []))
    fix_s = [n for n in fix_s if n in rank_s]
    if not fix_s:
        fix_s = _pick_cycle(rank_s, fix_total, idx + s_offset)
    else:
        for n in rank_s:
            if len(fix_s) >= fix_total:
                break
            if n not in fix_s:
                fix_s.append(n)
    fix_n = sorted(set(fix_n_fixed or []))
    fix_n = [n for n in fix_n if n in rank_n]

    rem_n = [n for n in rank_n if n not in fix_n]
    target_n = max(0, 15 - len(fix_s) - len(fix_n))
    n_sets = []
    for i in range(4):
        if not rem_n or target_n <= 0:
            n_sets.append([])
            continue
        rotated = _rotate(rem_n, n_offset + idx + i)
        n_sets.append(rotated[:target_n])

    jogos = [sorted(set(fix_s + fix_n + ns)) for ns in n_sets if ns or fix_s or fix_n]
    info = {
        "fix_s": sorted(fix_s),
        "fix_n": sorted(fix_n),
        "s1": [],
        "s2": [],
        "n1": sorted(n_sets[0]) if len(n_sets) > 0 else [],
        "n2": sorted(n_sets[1]) if len(n_sets) > 1 else [],
    }
    return jogos, info


def gerar_fixas_jogos(
    concursos_ids: List[Tuple[int, List[int]]],
    alvo: int,
    k: int,
    blocos: Optional[List[int]] = None,
    fixas_manuais: Optional[List[int]] = None,
    janela: int = 7,
) -> Tuple[List[str], List[str], List[List[int]], str]:
    if not concursos_ids:
        return [], [], [], "Atualize o banco pela API antes de gerar."
    concursos_nums = [nums for _, nums in concursos_ids]
    sorteadas, rank_s, rank_n, freq_janela, atraso = fixas_rank_candidatos(concursos_ids, janela)
    if not rank_s or not rank_n:
        return [], [], [], "Dados insuficientes para montar fixas."

    def _pick_cycle(lst: List[int], count: int, offset: int) -> List[int]:
        if not lst:
            return []
        out = []
        for i in range(count):
            out.append(lst[(offset + i) % len(lst)])
        return out

    fixas_manuais = sorted(set(fixas_manuais or []))
    sorteadas_set = set(sorteadas or [])
    auto_fixas = False
    if fixas_manuais:
        if len(fixas_manuais) != 8:
            return [], [], [], "Selecione exatamente 8 fixas para travar."
        if any(n not in sorteadas_set for n in fixas_manuais):
            return [], [], [], "As 8 fixas devem vir do ultimo concurso."
    else:
        auto_fixas = True

    blocos = [b for b in (blocos or []) if b > 0]
    alvo_base = max(1, int(alvo))
    if blocos:
        if len(blocos) >= 2:
            alvo_total = sum(blocos)
        else:
            alvo_total = max(alvo_base, blocos[0])
    else:
        alvo_total = alvo_base

    k = max(15, min(k, 17))
    rep_low, rep_high = rep_alvos_por_k(k)
    rep_low = rep_high = 8
    rep_targets = [rep_low, rep_high] if rep_low != rep_high else [rep_low]
    rep_label = " ou ".join(str(r) for r in rep_targets)
    rep_ratio = " (60/40)" if len(rep_targets) > 1 else ""

    janela_stats = min(40, len(concursos_nums))
    if janela_stats > 0:
        evens_list = [count_even(c) for c in concursos_nums[-janela_stats:]]
        sums_list = [sum(c) for c in concursos_nums[-janela_stats:]]
        ev_min = min(evens_list)
        ev_max = max(evens_list)
        sum_min_window = min(sums_list)
        sum_max_window = max(sums_list)
        scale = k / 15.0
        min_pares = max(0, int(math.floor(ev_min * scale)))
        max_pares = min(k, int(math.ceil(ev_max * scale)))
        min_soma = int(round(sum_min_window * scale))
        max_soma = int(round(sum_max_window * scale))
    else:
        min_pares = math.floor(k * 0.4)
        max_pares = math.ceil(k * 0.6)
        min_soma = int(round(180 * k / 15))
        max_soma = int(round(220 * k / 15))

    rep_dist = {}
    if len(concursos_nums) >= 2:
        last_pairs = min(40, len(concursos_nums) - 1)
        start_idx = len(concursos_nums) - 1 - last_pairs
        for i in range(start_idx, len(concursos_nums) - 1):
            rep = len(set(concursos_nums[i]) & set(concursos_nums[i + 1]))
            rep_dist[rep] = rep_dist.get(rep, 0) + 1
    if rep_dist:
        min_rep = min(rep_dist)
        max_rep = min(max(rep_dist), k)
    else:
        min_rep = 7
        max_rep = min(10, int(round(k * 0.6)))
    min_rep = min(min_rep, rep_targets[0])
    max_rep = max(max_rep, rep_targets[-1])

    hist_masks = []
    for c in concursos_nums:
        mask = 0
        for n in c:
            mask |= 1 << (n - 1)
        hist_masks.append(mask)
    ultimo = set(concursos_nums[-1])
    max_hist_hit = 13

    fix_s_base = [n for n in fixas_manuais if n in sorteadas_set]
    fix_n_base = [n for n in fixas_manuais if n not in sorteadas_set]
    allowed_k = []
    if fixas_manuais:
        for rep_target in rep_targets:
            if len(fix_s_base) <= rep_target and len(fix_n_base) <= (k - rep_target):
                allowed_k.append(rep_target)
        if not allowed_k:
            return [], [], [], f"As 8 fixas selecionadas impedem repetir {rep_label} do ultimo concurso."

    def _passa_filtros(jogo: List[int], expected_rep: int, relax: bool = False) -> Tuple[bool, Optional[List[str]]]:
        if len(jogo) != k:
            return False, None
        pares = count_even(jogo)
        min_p = max(0, min_pares - 1) if relax else min_pares
        max_p = min(k, max_pares + 1) if relax else max_pares
        if pares < min_p or pares > max_p:
            return False, None
        seq_groups = None
        seq3, max_run = contar_sequencias(jogo)
        if k == 15:
            seq_groups = grupos_seq15(seq3, max_run)
            if not seq_groups:
                return False, None
        else:
            if max_run > (5 if relax else 4):
                return False, None
        rep = len(set(jogo) & ultimo)
        if rep != expected_rep:
            return False, None
        if rep < min_rep or rep > max_rep:
            return False, None
        soma = sum(jogo)
        min_s = min_soma - 10 if relax else min_soma
        max_s = max_soma + 10 if relax else max_soma
        if soma < min_s or soma > max_s:
            return False, None
        mask = 0
        for n in jogo:
            mask |= 1 << (n - 1)
        max_hit = 0
        for hm in hist_masks:
            h = (mask & hm).bit_count()
            if h > max_hit:
                max_hit = h
            if max_hit > max_hist_hit:
                return False, None
        return True, seq_groups

    jogos_out: List[List[int]] = []
    linhas: List[str] = []
    detalhes: List[str] = []
    jogos_seen = set()
    fixed_count = {n: 0 for n in range(1, 26)}
    num_blocos = max(1, math.ceil(alvo_total / 4))
    alvo_full = num_blocos * 4
    max_blocos = max(1, num_blocos * 3)
    fixas_auto_by_block: Dict[int, List[int]] = {}
    if auto_fixas:
        for b in range(max_blocos):
            fixas_auto_by_block[b] = _pick_cycle(rank_s, 8, b * 2)
    dist_min_base = 2
    dist_min_used = dist_min_base
    max_tentativas_bloco = 60
    max_fixed = max(2, math.ceil(num_blocos * 0.5))
    seq_targets = None
    seq_counts: Dict[str, int] = {}
    if k == 15:
        weights = {"g55": 0.55, "g35": 0.35, "g10": 0.10}
        raw = {g: alvo_total * w for g, w in weights.items()}
        seq_targets = {g: int(math.floor(v)) for g, v in raw.items()}
        rest = alvo_total - sum(seq_targets.values())
        if rest > 0:
            fracs = sorted(((raw[g] - seq_targets[g], g) for g in seq_targets), reverse=True)
            for i in range(rest):
                seq_targets[fracs[i % len(fracs)][1]] += 1
        seq_counts = {g: 0 for g in seq_targets}

    def _pick_seq_group(groups: Optional[List[str]], allow_overflow: bool = False) -> Optional[str]:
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
        return min(groups, key=lambda g: seq_counts.get(g, 0) / max(seq_targets.get(g, 1), 1))

    def _rotate(lst: List[int], offset: int) -> List[int]:
        if not lst:
            return lst
        off = offset % len(lst)
        return lst[off:] + lst[:off] if off else list(lst)

    def _split_alt(lst: List[int], size: int) -> Tuple[List[int], List[int]]:
        g1, g2 = [], []
        for i, n in enumerate(lst):
            (g1 if i % 2 == 0 else g2).append(n)
        return g1[:size], g2[:size]

    def _select_fixas(rank_list: List[int], count: int, offset: int) -> List[int]:
        rotated = _rotate(rank_list, offset)
        picks = []
        for n in rotated:
            if fixed_count[n] >= max_fixed:
                continue
            picks.append(n)
            if len(picks) >= count:
                return picks
        if len(picks) < count:
            for n in rotated:
                if n in picks:
                    continue
                picks.append(n)
                if len(picks) >= count:
                    break
        return picks[:count]

    def _dist_ok(jogo: List[int], dist_min: int) -> bool:
        for j in jogos_out:
            if len(set(jogo) ^ set(j)) < dist_min:
                return False
        return True

    def _try_block(block_idx: int, relax: bool = False, dist_min: int = 3) -> bool:
        if auto_fixas:
            k_block = rep_high
        elif fixas_manuais:
            if len(allowed_k) == 1:
                k_block = allowed_k[0]
            else:
                k_block = rep_high if (block_idx % 5) < 3 else rep_low
        else:
            k_block = rep_high if (block_idx % 5) < 3 else rep_low

        if auto_fixas:
            fix_s = list(fixas_auto_by_block.get(block_idx, _pick_cycle(rank_s, 8, block_idx)))
            fix_n = []
            fix_s_count = len(fix_s)
            fix_n_count = 0
        elif fixas_manuais:
            fix_s = list(fix_s_base)
            fix_n = list(fix_n_base)
            fix_s_count = len(fix_s)
            fix_n_count = len(fix_n)
        elif k_block >= rep_high:
            fix_s_count = 3
            fix_n_count = 2
            fix_s = []
            fix_n = []
        else:
            fix_s_count = 2
            fix_n_count = 4
            fix_s = []
            fix_n = []

        group_s = k_block - fix_s_count
        group_n = (k - k_block) - fix_n_count
        if group_s < 0 or group_n < 0:
            return False

        for attempt in range(max_tentativas_bloco):
            s_offset = block_idx * 3 + attempt
            n_offset = block_idx * 5 + attempt
            if not fixas_manuais and not auto_fixas:
                fix_s = _select_fixas(rank_s, fix_s_count, s_offset)
                fix_n = _select_fixas(rank_n, fix_n_count, n_offset)
                if len(fix_s) < fix_s_count or len(fix_n) < fix_n_count:
                    continue

            rem_s = [n for n in _rotate(rank_s, s_offset) if n not in fix_s]
            rem_n = [n for n in _rotate(rank_n, n_offset) if n not in fix_n]
            if len(rem_s) < group_s or len(rem_n) < group_n:
                continue

            rng = random.Random((block_idx + 1) * 1000 + attempt * 7)
            pool_s = list(rem_s)
            if group_s > 0 and len(pool_s) >= group_s * 2:
                pool_s = pool_s[: group_s * 2]
            rng.shuffle(pool_s)
            pool_n = list(rem_n)
            if group_n > 0 and len(pool_n) >= group_n * 2:
                pool_n = pool_n[: group_n * 2]
            rng.shuffle(pool_n)
            if group_s <= 0:
                s1 = []
                s2 = []
            elif len(pool_s) >= group_s * 2:
                s1, s2 = _split_alt(pool_s, group_s)
            else:
                s1 = rng.sample(pool_s, group_s)
                s2 = rng.sample(pool_s, group_s)
            if group_n <= 0:
                n1 = []
                n2 = []
            elif len(pool_n) >= group_n * 2:
                n1, n2 = _split_alt(pool_n, group_n)
            else:
                n1 = rng.sample(pool_n, group_n)
                n2 = rng.sample(pool_n, group_n)

            if group_s <= 0:
                n3 = _rotate(pool_n, group_n)[:group_n] if pool_n and group_n > 0 else []
                n4 = _rotate(pool_n, group_n * 2)[:group_n] if pool_n and group_n > 0 else []
                jogos_batch = [
                    sorted(set(fix_s + fix_n + n1)),
                    sorted(set(fix_s + fix_n + n2)),
                    sorted(set(fix_s + fix_n + n3)),
                    sorted(set(fix_s + fix_n + n4)),
                ]
            else:
                a = sorted(fix_s + s1)
                b = sorted(fix_s + s2)
                c = sorted(fix_n + n1)
                d = sorted(fix_n + n2)
                jogos_batch = [
                    sorted(set(a + c)),
                    sorted(set(a + d)),
                    sorted(set(b + c)),
                    sorted(set(b + d)),
                ]

            added = 0
            for jogo in jogos_batch:
                if len(jogos_out) >= alvo_full:
                    break
                if len(jogo) != k:
                    continue
                key = tuple(jogo)
                if key in jogos_seen:
                    continue
                ok, seq_groups = _passa_filtros(jogo, expected_rep=k_block, relax=relax)
                if not ok:
                    continue
                sel_group = _pick_seq_group(seq_groups, allow_overflow=relax) if seq_targets else None
                if seq_targets and sel_group is None:
                    continue
                if not _dist_ok(jogo, dist_min):
                    continue
                jogos_seen.add(key)
                jogos_out.append(jogo)
                added += 1
                if sel_group:
                    seq_counts[sel_group] = seq_counts.get(sel_group, 0) + 1

            if added:
                for n in fix_s + fix_n:
                    fixed_count[n] += 1
                lote_idx = len(detalhes) // 2 + 1
                tag_relax = " (relax)" if relax else ""
                detalhes.append(
                    f"Lote {lote_idx} (k={k_block}{tag_relax}): Fixas S={_format_nums(fix_s)} | Fixas N={_format_nums(fix_n)}"
                )
                detalhes.append(
                    f"Gs1={_format_nums(s1)} Gs2={_format_nums(s2)} Gn1={_format_nums(n1)} Gn2={_format_nums(n2)}"
                )
                return True
        return False

    for idx in range(max_blocos):
        if len(jogos_out) >= alvo_full:
            break
        _try_block(idx, relax=False, dist_min=dist_min_base)

    if len(jogos_out) < alvo_full:
        for idx in range(max_blocos):
            if len(jogos_out) >= alvo_full:
                break
            _try_block(idx, relax=True, dist_min=dist_min_base)

    if len(jogos_out) < alvo_full:
        before_relax2 = len(jogos_out)
        dist_relax2 = max(2, dist_min_base - 1)
        for idx in range(max_blocos):
            if len(jogos_out) >= alvo_full:
                break
            _try_block(idx, relax=True, dist_min=dist_relax2)
        if len(jogos_out) > before_relax2:
            dist_min_used = dist_relax2

    if len(jogos_out) < alvo_full:
        before_relax3 = len(jogos_out)
        dist_relax3 = 0
        for idx in range(max_blocos):
            if len(jogos_out) >= alvo_full:
                break
            _try_block(idx, relax=True, dist_min=dist_relax3)
        if len(jogos_out) > before_relax3:
            dist_min_used = dist_relax3

    if not jogos_out:
        return [], [], [], "Nenhum jogo passou pelos filtros."
    total_gerados = len(jogos_out)
    if total_gerados < alvo_total:
        detalhes.append(f"Gerados {total_gerados} jogos de {alvo_total} solicitados.")
    elif total_gerados > alvo_total:
        detalhes.append(f"Gerados {total_gerados} jogos, exibindo {alvo_total}.")

    jogos_final = jogos_out[:alvo_total]
    for i, jogo in enumerate(jogos_final, 1):
        rep = len(set(jogo) & ultimo)
        linhas.append(f"{i:>3}: " + _format_nums(jogo) + f"  | Rep.c/ultimo: {rep}")

    header = [
        f"Concurso anterior: {concursos_ids[-1][0]}",
        f"Repetidos alvo: {rep_label}{rep_ratio} | Dist min {dist_min_used}",
        f"Pares {min_pares}-{max_pares} | Soma {min_soma}-{max_soma}",
    ] + detalhes
    if blocos:
        header.insert(1, f"Blocos: {','.join(str(b) for b in blocos)}")
    if auto_fixas:
        header.insert(1, "Fixas auto: variam por bloco (8 do ultimo concurso)")
    elif fixas_manuais:
        header.insert(1, f"Fixas manuais: {_format_nums(fixas_manuais)}")

    return header, linhas, jogos_final, ""


def simular_inteligente(
    concursos_ids: List[Tuple[int, List[int]]],
    idx: int,
    alvo: int,
    k: int,
    blocos: Optional[List[int]],
    trocar_blocos: bool,
    troca_n: int,
    fixas: Optional[List[int]],
) -> Tuple[List[str], List[str], List[str], List[List[int]], float, str]:
    if idx < 0 or idx + 1 >= len(concursos_ids):
        return [], [], [], [], 0.0, "Selecione um concurso com proximo disponivel."
    concursos_base = [nums for _, nums in concursos_ids[: idx + 1]]
    base_id = concursos_ids[idx][0]
    prox_id, resultado = concursos_ids[idx + 1]

    header, _, jogos, custo, msg = gerar_inteligente_base(
        concursos=concursos_base,
        alvo=alvo,
        k=k,
        titulo="Simulador",
        render=False,
        bloco_tamanhos=blocos if blocos else None,
        trocar_blocos=trocar_blocos,
        troca_n=troca_n,
        fixas=fixas if fixas else None,
        extra_analise=True,
    )
    if msg:
        return [], [], [], [], 0.0, msg
    if not jogos:
        return [], [], [], [], 0.0, "Nenhum jogo gerado para simular."

    resultado_set = set(resultado)
    hits_list = []
    linhas_out = []
    for i, jogo in enumerate(jogos, 1):
        hits = len(set(jogo) & resultado_set)
        hits_list.append(hits)
        linhas_out.append(f"{i:>3}: " + _format_nums(jogo) + f"  | Acertos: {hits}")

    media = sum(hits_list) / len(hits_list)
    resumo = [
        f"Concurso base: {base_id}  | Proximo: {prox_id}",
        "Resultado do proximo: " + _format_nums(resultado),
        f"Acertos: max {max(hits_list)} | min {min(hits_list)} | media {media:.2f}",
        f"Custo total: R$ {custo:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
    ]
    return resumo, header, linhas_out, jogos, custo, ""


def simular_fixas(
    concursos_ids: List[Tuple[int, List[int]]],
    idx: int,
    alvo: int,
    k: int,
    blocos: Optional[List[int]],
) -> Tuple[List[str], List[str], List[str], List[List[int]], float, str]:
    if idx < 0 or idx + 1 >= len(concursos_ids):
        return [], [], [], [], 0.0, "Selecione um concurso com proximo disponivel."
    subset = concursos_ids[: idx + 1]
    header, _, jogos, msg = gerar_fixas_jogos(
        subset,
        alvo=alvo,
        k=k,
        blocos=blocos,
        fixas_manuais=None,
        janela=7,
    )
    if msg:
        return [], [], [], [], 0.0, msg
    if not jogos:
        return [], [], [], [], 0.0, "Nenhum jogo gerado para simular."

    base_id = concursos_ids[idx][0]
    prox_id, resultado = concursos_ids[idx + 1]
    resultado_set = set(resultado)
    hits_list = []
    linhas_out = []
    for i, jogo in enumerate(jogos, 1):
        hits = len(set(jogo) & resultado_set)
        hits_list.append(hits)
        linhas_out.append(f"{i:>3}: " + _format_nums(jogo) + f"  | Acertos: {hits}")

    media = sum(hits_list) / len(hits_list)
    custo = calcular_custo(len(jogos), k)
    resumo = [
        f"Concurso base: {base_id}  | Proximo: {prox_id}",
        "Resultado do proximo: " + _format_nums(resultado),
        f"Acertos: max {max(hits_list)} | min {min(hits_list)} | media {media:.2f}",
        f"Custo total: R$ {custo:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
    ]
    return resumo, header, linhas_out, jogos, custo, ""


def _build_ai_prompt(
    concursos_base: List[Tuple[int, List[int]]],
    k: int,
    alvo: int,
    janela: int,
    extra: str,
    base_mode: bool = False,
) -> str:
    usados = concursos_base[-janela:] if janela > 0 else concursos_base
    linhas = [f"{cid}: {_format_nums(nums)}" for cid, nums in usados]
    hist = "\n".join(linhas) if linhas else "-"
    extra = extra.strip()
    extra_txt = f"\nInstrucao extra: {extra}" if extra else ""
    base_txt = "\nEsses jogos serao usados como base para desdobramento 19->15." if base_mode else ""
    return (
        f"Gere {alvo} jogos da Lotofacil com {k} dezenas entre 1 e 25.\n"
        "Regras:\n"
        f"- cada jogo deve ter exatamente {k} numeros unicos\n"
        "- nao repita jogos\n"
        "- ordene os numeros em ordem crescente\n"
        "- responda apenas com linhas de numeros separados por espaco\n"
        f"- entregue exatamente {alvo} linhas\n"
        "\nHistorico de concursos (ordem crescente):\n"
        f"{hist}{base_txt}{extra_txt}\n"
    )


def _mask_from_jogo(jogo: List[int]) -> int:
    mask = 0
    for n in jogo:
        mask |= 1 << (n - 1)
    return mask


def _build_hist_masks(concursos: List[List[int]]) -> List[int]:
    return [_mask_from_jogo(c) for c in concursos]


def _rank_games_history(
    jogos: List[List[int]],
    hist_masks: List[int],
    min_hit: int,
) -> List[Tuple[int, List[int]]]:
    ranked = []
    for jogo in jogos:
        mask = _mask_from_jogo(jogo)
        score = 0
        for hm in hist_masks:
            if (mask & hm).bit_count() >= min_hit:
                score += 1
        ranked.append((score, jogo))
    ranked.sort(key=lambda x: (-x[0], x[1]))
    return ranked


def _calc_hist_filtros(concursos: List[List[int]], k: int) -> Tuple[int, int, int, int, int]:
    if not concursos:
        return 170, 250, 6, 5, 10
    janela = min(AI_JANELA_DEFAULT, len(concursos))
    window = concursos[-janela:]
    evens_list = [count_even(c) for c in window]
    sums_list = [sum(c) for c in window]
    seq_list = [longest_run(c) for c in window]
    scale = k / 15.0
    min_pares = max(0, int(math.floor(min(evens_list) * scale)))
    max_pares = min(k, int(math.ceil(max(evens_list) * scale)))
    min_soma = int(round(min(sums_list) * scale))
    max_soma = int(round(max(sums_list) * scale))
    seq_max = max(4, min(6, max(seq_list)))
    return min_soma, max_soma, seq_max, min_pares, max_pares


def _ai_chat_completion(
    api_url: str,
    api_key: str,
    model: str,
    temperature: float,
    prompt: str,
    max_tokens: int,
) -> str:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": "Voce gera jogos da Lotofacil. Responda apenas com linhas de numeros."},
            {"role": "user", "content": prompt},
        ],
    }
    resp = requests.post(api_url, json=payload, headers=headers, timeout=OPENAI_TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    text = ""
    choices = data.get("choices") or []
    if choices:
        msg = choices[0].get("message") or {}
        text = msg.get("content") or ""
    if not text:
        raise RuntimeError("Resposta vazia da API.")
    return text


def simular_ia(
    concursos_ids: List[Tuple[int, List[int]]],
    idx: int,
    alvo: int,
    provider: str,
    api_key: str,
    model: str,
    temperature: float,
    extra: str,
    learn_mode: bool = False,
) -> Tuple[List[str], List[str], List[List[int]], float, str]:
    if idx < 0 or idx + 1 >= len(concursos_ids):
        return [], [], [], 0.0, "Selecione um concurso com proximo disponivel."
    cfg = AI_PROVIDER_CONFIG.get(provider) or AI_PROVIDER_CONFIG["openai"]
    if not api_key:
        api_key = os.environ.get(cfg["env_key"], "").strip()
    if not api_key:
        return [], [], [], 0.0, f"Informe a chave da API {cfg['label']}."

    concursos_base = list(concursos_ids[: idx + 1])
    base_id = concursos_ids[idx][0]
    prox_id, resultado = concursos_ids[idx + 1]

    base_k = 19
    janela = AI_JANELA_DEFAULT
    prompt = _build_ai_prompt(concursos_base, base_k, AI_BASE_CANDIDATES, janela, extra, base_mode=True)
    model = model.strip() or cfg["default_model"]
    temperature = float(temperature)
    max_tokens = max(256, AI_BASE_CANDIDATES * base_k * 4)

    text = _ai_chat_completion(cfg["api_url"], api_key, model, temperature, prompt, max_tokens)
    base_list = parse_jogos_ia(text, base_k, AI_BASE_CANDIDATES)
    if not base_list:
        return [], [], [], 0.0, "Nenhum jogo base valido retornado pela IA."

    concursos_nums = [nums for _, nums in concursos_base]
    concursos_hist = concursos_nums[-AI_JANELA_DEFAULT:] if concursos_nums else []
    hist_masks = _build_hist_masks(concursos_hist) if concursos_hist else []

    k = 15
    max_hist = 13
    max_rep = rep_alvos_por_k(k)[1]
    rng = random.Random()

    best_score = -1
    best_base = None
    best_filters = None
    best_top: List[List[int]] = []
    best_total_des = 0
    best_restantes = 0

    for base in base_list:
        try:
            jogos = fechamento_19_para_15(base, None, "completo", None)
        except Exception:
            continue
        total_desdobramento = len(jogos)
        soma_min, soma_max, seq_max, pares_min, pares_max = _calc_hist_filtros(concursos_hist, k)

        filtros = [{
            "soma_min": soma_min,
            "soma_max": soma_max,
            "seq_max": seq_max,
            "pares_min": pares_min,
            "pares_max": pares_max,
        }]
        for _ in range(max(1, AI_FILTER_TRIALS - 1)):
            smn = max(0, soma_min + rng.randint(-10, 10))
            smx = max(0, soma_max + rng.randint(-10, 10))
            if smn > smx:
                smn, smx = smx, smn
            pmn = max(0, min(k, pares_min + rng.randint(-1, 1)))
            pmx = max(0, min(k, pares_max + rng.randint(-1, 1)))
            if pmn > pmx:
                pmn, pmx = pmx, pmn
            sx = max(3, min(6, seq_max + rng.randint(-1, 1)))
            filtros.append({
                "soma_min": smn,
                "soma_max": smx,
                "seq_max": sx,
                "pares_min": pmn,
                "pares_max": pmx,
            })

        for f in filtros:
            jogos_filtrados = aplica_filtros_basicos(
                jogos,
                soma_min=f["soma_min"],
                soma_max=f["soma_max"],
                seq_max=f["seq_max"],
                pares_min=f["pares_min"],
                pares_max=f["pares_max"],
            )
            if concursos_hist:
                jogos_filtrados = filtro_historico(
                    jogos_filtrados,
                    max_acertos=max_hist,
                    concursos=concursos_hist,
                )
            if concursos_nums:
                jogos_filtrados = filtro_ultimo(
                    jogos_filtrados,
                    max_repetidos=max_rep,
                    ultimo=concursos_nums[-1],
                )
            if not jogos_filtrados:
                continue
            ranked_hist = _rank_games_history(jogos_filtrados, hist_masks, AI_HIST_HIT_TARGET) if hist_masks else [(0, j) for j in jogos_filtrados]
            top_n = min(alvo, len(ranked_hist)) if alvo > 0 else len(ranked_hist)
            top = ranked_hist[:top_n]
            score = sum(s for s, _ in top)
            if score > best_score:
                best_score = score
                best_base = base
                best_filters = f
                best_top = [j for _, j in top]
                best_total_des = total_desdobramento
                best_restantes = len(jogos_filtrados)

    if not best_top or not best_base or not best_filters:
        return [], [], [], 0.0, "Nenhuma combinacao de base e filtros funcionou."

    resultado_set = set(resultado)
    ranked = sorted(
        ((len(set(jogo) & resultado_set), jogo) for jogo in best_top),
        key=lambda x: (-x[0], x[1]),
    )
    ranked = ranked[: min(alvo, len(ranked))] if alvo > 0 else ranked

    hits_list = []
    linhas_out = []
    for i, (hits, jogo) in enumerate(ranked, 1):
        hits_list.append(hits)
        linhas_out.append(f"{i:>3}: " + _format_nums(jogo) + f"  | Acertos: {hits}")

    media = sum(hits_list) / len(hits_list)
    custo = calcular_custo(len(ranked), k)
    provider_label = cfg["label"]
    resumo = [
        f"Concurso base: {base_id}  | Proximo: {prox_id}",
        "Resultado do proximo: " + _format_nums(resultado),
        "Base IA (19): " + _format_nums(best_base),
        f"Desdobramento 19->15: {best_total_des} jogos",
        f"Filtros: soma {best_filters['soma_min']}-{best_filters['soma_max']} | pares {best_filters['pares_min']}-{best_filters['pares_max']} | seq max {best_filters['seq_max']} | hist max {max_hist} | rep ultimo <= {max_rep}",
        f"IA ({provider_label}, {model}, temp {temperature:.2f}, janela {janela})",
        f"Melhores {len(ranked)} jogos por acertos",
        f"Acertos: max {max(hits_list)} | min {min(hits_list)} | media {media:.2f}",
        f"Custo total: R$ {custo:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
    ]
    resumo.insert(5, f"Treino (ultimos {len(concursos_hist)}): score >=11 = {best_score}")
    if best_restantes < best_total_des:
        resumo.insert(6, f"Restaram {best_restantes} jogos apos filtros.")

    return resumo, linhas_out, [list(j) for _, j in ranked], custo, ""

class WMPOPHandler(BaseHTTPRequestHandler):
    server_version = "WMPOPWeb/0.1"

    def _send_json(self, data, status: int = 200):
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, path: str):
        if not path or not os.path.isfile(path):
            self.send_error(404, "Not Found")
            return
        ext = os.path.splitext(path)[1].lower()
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".png": "image/png",
            ".ico": "image/x-icon",
            ".svg": "image/svg+xml",
        }.get(ext, "application/octet-stream")
        with open(path, "rb") as f:
            raw = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith("/api/"):
            self._send_json({"error": "not found"}, status=404)
            return
        if path in ("", "/"):
            file_path = os.path.join(WEB_DIR, "index.html")
            self._send_file(file_path)
            return
        target = _safe_join(WEB_DIR, path)
        self._send_file(target)

    def do_POST(self):
        path = urlparse(self.path).path
        length = _coerce_int(self.headers.get("Content-Length", 0), 0, 0, 10_000_000)
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._send_json({"error": "invalid json"}, status=400)
            return

        if path == "/api/principal/generate":
            self._handle_principal_generate(payload)
            return
        if path == "/api/principal/inteligente":
            self._handle_principal_inteligente(payload)
            return
        if path == "/api/principal/salvar":
            self._handle_principal_salvar(payload)
            return
        if path == "/api/salvos/list":
            self._handle_salvos_list(payload)
            return
        if path == "/api/salvos/delete":
            self._handle_salvos_delete(payload)
            return
        if path == "/api/avancada/gerar":
            self._handle_avancada_gerar(payload)
            return
        if path == "/api/simulador/concursos":
            self._handle_simulador_concursos(payload)
            return
        if path == "/api/simulador/inteligente":
            self._handle_simulador_inteligente(payload)
            return
        if path == "/api/simulador/fixas":
            self._handle_simulador_fixas(payload)
            return
        if path == "/api/simulador/ia":
            self._handle_simulador_ia(payload)
            return
        if path == "/api/fixas/stats":
            self._handle_fixas_stats(payload)
            return
        if path == "/api/fixas/sugerir":
            self._handle_fixas_sugerir(payload)
            return
        if path == "/api/fixas/gerar":
            self._handle_fixas_gerar(payload)
            return
        if path == "/api/config/db_stats":
            self._handle_db_stats(payload)
            return
        if path == "/api/config/db_update":
            self._handle_db_update(payload)
            return
        if path == "/api/config/db_delete_last":
            self._handle_db_delete_last(payload)
            return
        if path == "/api/config/premios_get":
            self._handle_premios_get(payload)
            return
        if path == "/api/config/premios_set":
            self._handle_premios_set(payload)
            return
        if path == "/api/insights":
            self._handle_insights(payload)
            return
        if path == "/api/corrigidor/concursos":
            self._handle_corrigidor_concursos(payload)
            return
        if path == "/api/corrigidor/sortear":
            self._handle_corrigidor_sortear(payload)
            return
        if path == "/api/corrigidor/corrigir":
            self._handle_corrigidor_corrigir(payload)
            return

        self._send_json({"error": "not found"}, status=404)

    def _handle_principal_generate(self, payload):
        dezenas = _coerce_int(payload.get("dezenas"), 15, 15, 19)
        qtd = _coerce_int(payload.get("qtd"), 10, 1, 5000)
        max_acertos = _coerce_int(payload.get("max_acertos"), 13, 10, 15)
        selected = _unique_sorted(payload.get("selected", []), 1, 25)
        if len(selected) < dezenas:
            self._send_json({"error": "Selecione ao menos as dezenas necessarias."}, status=400)
            return
        try:
            if qtd_concursos_no_banco(DB_PATH) == 0:
                baixar_concursos_e_salvar(DB_PATH)
            linhas, custo, jogos = gerar_jogos_filtrados(
                numeros_selecionados=selected,
                dezenas_por_jogo=dezenas,
                qtd_jogos=qtd,
                db_path=DB_PATH,
                max_acertos_permitido=max_acertos,
                usar_multiprocess=False,
            )
        except Exception as exc:
            self._send_json({"error": f"Falha ao gerar: {exc}"}, status=500)
            return
        self._send_json({"linhas": linhas, "custo": custo, "jogos": jogos})

    def _handle_principal_inteligente(self, payload):
        k = _coerce_int(payload.get("k"), 15, 15, 20)
        qtd = _coerce_int(payload.get("qtd"), 10, 1, 5000)
        troca_n = _coerce_int(payload.get("troca_n"), 3, 1, 6)
        trocar_blocos = bool(payload.get("trocar_blocos", True))
        blocos_raw = payload.get("blocos") or []
        if isinstance(blocos_raw, str):
            blocos = parse_blocos(blocos_raw)
        else:
            blocos = [int(b) for b in blocos_raw if str(b).isdigit() and int(b) > 0]
        fixas = normalizar_dezenas(payload.get("fixas", []))
        try:
            concursos = obter_concursos(DB_PATH)
            if not concursos:
                baixar_concursos_e_salvar(DB_PATH)
                concursos = obter_concursos(DB_PATH)
            header, linhas, jogos, custo, msg = gerar_inteligente_base(
                concursos=concursos,
                alvo=qtd,
                k=k,
                titulo="Gerar inteligente",
                render=False,
                bloco_tamanhos=blocos if blocos else None,
                trocar_blocos=trocar_blocos,
                troca_n=troca_n,
                fixas=fixas if fixas else None,
                extra_analise=True,
            )
        except Exception as exc:
            self._send_json({"error": f"Falha ao gerar: {exc}"}, status=500)
            return
        if msg:
            self._send_json({"error": msg}, status=400)
            return
        self._send_json({"header": header, "linhas": linhas, "custo": custo, "jogos": jogos})

    def _handle_principal_salvar(self, payload):
        jogos_raw = payload.get("jogos") or []
        jogos = []
        for jogo in jogos_raw:
            nums = normalizar_dezenas(jogo)
            if not nums:
                continue
            jogos.append(nums)
        if not jogos:
            self._send_json({"error": "Nenhum jogo valido para salvar."}, status=400)
            return
        dezenas = len(jogos[0])
        linhas = [" ".join(f"{n:02d}" for n in jogo) for jogo in jogos]
        descricao = payload.get("descricao") or f"{len(linhas)} jogos de {dezenas} dezenas"
        batch = {
            "timestamp": datetime.now(),
            "qtd": len(linhas),
            "dezenas": dezenas,
            "jogos": jogos,
            "linhas": linhas,
            "descricao": descricao,
        }
        try:
            batch_id = salvar_conjunto_jogos(batch, DB_PATH)
        except Exception as exc:
            self._send_json({"error": f"Falha ao salvar: {exc}"}, status=500)
            return
        self._send_json({"id": batch_id or 0, "qtd": len(linhas)})

    def _handle_salvos_list(self, payload):
        try:
            batches = listar_jogos_salvos(DB_PATH)
        except Exception as exc:
            self._send_json({"error": f"Falha ao listar: {exc}"}, status=500)
            return
        out = []
        for b in batches:
            ts = b.get("timestamp")
            ts_text = ts.isoformat() if hasattr(ts, "isoformat") else ""
            out.append(
                {
                    "id": b.get("id"),
                    "criado_em": ts_text,
                    "descricao": b.get("descricao") or "",
                    "dezenas": b.get("dezenas") or 0,
                    "qtd": b.get("qtd") or 0,
                    "linhas": b.get("linhas") or [],
                    "jogos": b.get("jogos") or [],
                }
            )
        self._send_json({"batches": out})

    def _handle_salvos_delete(self, payload):
        batch_id = payload.get("id")
        try:
            bid = int(batch_id)
        except (TypeError, ValueError):
            self._send_json({"error": "ID invalido."}, status=400)
            return
        try:
            deleted = apagar_jogo_salvo(bid, DB_PATH)
        except Exception as exc:
            self._send_json({"error": f"Falha ao apagar: {exc}"}, status=500)
            return
        self._send_json({"deleted": deleted})

    def _handle_avancada_gerar(self, payload):
        idx = _coerce_int(payload.get("idx"), -1, -1, 999999)
        a_count_raw = payload.get("a_count")
        a_random = bool(payload.get("a_random", False))
        if isinstance(a_count_raw, str) and a_count_raw.strip().lower() == "random":
            a_random = True
        a_count = _coerce_int(a_count_raw, 8, 7, 10)
        qtd = _coerce_int(payload.get("qtd"), 100, 1, 5000)
        seed = _coerce_int(payload.get("seed"), 123, 0, 999999)
        random_pct = _coerce_int(payload.get("random_pct"), 35, 0, 100)
        dist_min = _coerce_int(payload.get("dist_min"), 1, 0, 10)
        usar_hist = bool(payload.get("usar_hist", True))
        hist_max = _coerce_int(payload.get("hist_max"), 13, 10, 15)
        auto_excluir = bool(payload.get("auto_excluir", False))
        auto_exc_a_count = _coerce_int(payload.get("auto_exc_a"), 2, 0, 5)
        auto_exc_b_count = _coerce_int(payload.get("auto_exc_b"), 2, 0, 5)
        auto_exc_refresh = _coerce_int(payload.get("auto_exc_refresh"), 10, 1, 5000)
        excluir_a = normalizar_dezenas(payload.get("excluir_a", []))
        excluir_b = normalizar_dezenas(payload.get("excluir_b", []))
        blocos_excluir = _parse_blocos_excluir(payload.get("excluir_blocos", ""))

        if qtd_concursos_no_banco(DB_PATH) == 0:
            baixar_concursos_e_salvar(DB_PATH)
        concursos_ids = obter_concursos_com_ids(DB_PATH) or []
        concursos = [nums for _, nums in concursos_ids]
        if not concursos_ids:
            self._send_json({"error": "Atualize o banco antes de usar a funcao avancada."}, status=400)
            return
        if idx < 0 or idx >= len(concursos_ids):
            self._send_json({"error": "Concurso invalido."}, status=400)
            return

        concurso_id, dezenas = concursos_ids[idx]
        grupo_a = sorted(dezenas)
        set_a = set(grupo_a)
        grupo_b = [n for n in range(1, 26) if n not in set_a]

        base_pool_a = [n for n in grupo_a if n not in set(excluir_a)]
        base_pool_b = [n for n in grupo_b if n not in set(excluir_b)]

        rng = random.Random(seed)
        auto_exc_a: List[int] = []
        auto_exc_b: List[int] = []
        def _apply_auto_excluir():
            nonlocal auto_exc_a, auto_exc_b
            auto_exc_a = []
            auto_exc_b = []
            if auto_excluir:
                if base_pool_a and auto_exc_a_count > 0:
                    auto_exc_a = rng.sample(base_pool_a, k=min(auto_exc_a_count, len(base_pool_a)))
                if base_pool_b and auto_exc_b_count > 0:
                    auto_exc_b = rng.sample(base_pool_b, k=min(auto_exc_b_count, len(base_pool_b)))
            pool_a = [n for n in base_pool_a if n not in set(auto_exc_a)]
            pool_b = [n for n in base_pool_b if n not in set(auto_exc_b)]
            return pool_a, pool_b

        pool_a, pool_b = _apply_auto_excluir()

        min_a_allowed = max(7, 15 - len(pool_b))
        max_a_allowed = min(10, len(pool_a))
        if min_a_allowed > max_a_allowed:
            self._send_json({"error": "Intervalo valido para grupo A ficou vazio apos exclusoes."}, status=400)
            return
        if not a_random:
            if len(pool_a) < a_count:
                self._send_json({"error": "Grupo A ficou pequeno demais apos exclusoes."}, status=400)
                return
            if len(pool_b) < (15 - a_count):
                self._send_json({"error": "Grupo B ficou pequeno demais apos exclusoes."}, status=400)
                return

        freq = _freq_map(concursos)
        concursos_sets = [set(c) for c in concursos] if usar_hist else []

        jogos: List[List[int]] = []
        seen = set()
        attempts = 0
        max_attempts = max(1000, qtd * 200)
        while len(jogos) < qtd and attempts < max_attempts:
            attempts += 1
            if a_random:
                a_pick = rng.randint(min_a_allowed, max_a_allowed)
            else:
                a_pick = max(min_a_allowed, min(a_count, max_a_allowed))
            b_pick = 15 - a_pick
            pick_a = _pick_numbers(pool_a, a_pick, rng, freq, random_pct)
            pick_b = _pick_numbers(pool_b, b_pick, rng, freq, random_pct)
            jogo = sorted(pick_a + pick_b)
            if len(jogo) != 15:
                continue
            t = tuple(jogo)
            if t in seen:
                continue
            if blocos_excluir:
                tj = set(jogo)
                if any(b.issubset(tj) for b in blocos_excluir):
                    continue
            if usar_hist and concursos_sets:
                sj = set(jogo)
                if any(len(sj & c) > hist_max for c in concursos_sets):
                    continue
            jogos.append(jogo)
            seen.add(t)
            if auto_excluir and auto_exc_refresh > 0 and len(jogos) % auto_exc_refresh == 0:
                pool_a, pool_b = _apply_auto_excluir()
                min_a_allowed = max(7, 15 - len(pool_b))
                max_a_allowed = min(10, len(pool_a))
                if min_a_allowed > max_a_allowed:
                    break

        if dist_min > 0:
            jogos = jogos_com_distancia_minima(jogos, dist_min)

        rows: List[Dict[str, Any]] = []
        for i, j in enumerate(jogos, start=1):
            rows.append(
                {
                    "idx": i,
                    "dezenas": to_line(j),
                    "a_count": len([n for n in j if n in set_a]),
                    "b_count": len([n for n in j if n not in set_a]),
                    "soma": sum(j),
                    "pares": count_even(j),
                    "seq_max": longest_run(j),
                }
            )

        msg = ""
        if len(jogos) < qtd:
            msg = f"Gerados {len(jogos)} de {qtd} jogos."

        self._send_json(
            {
                "rows": rows,
                "jogos": jogos,
                "grupo_a": grupo_a,
                "grupo_b": grupo_b,
                "concurso_id": concurso_id,
                "auto_excluir": {"a": auto_exc_a, "b": auto_exc_b},
                "msg": msg,
            }
        )

    def _handle_simulador_concursos(self, payload):
        if qtd_concursos_no_banco(DB_PATH) == 0:
            baixar_concursos_e_salvar(DB_PATH)
        concursos = obter_concursos_com_ids(DB_PATH) or []
        ids = [cid for cid, _ in concursos]
        concs = [nums for _, nums in concursos]
        self._send_json({"ids": ids, "dezenas": concs})

    def _handle_simulador_inteligente(self, payload):
        concursos = obter_concursos_com_ids(DB_PATH) or []
        try:
            idx = int(payload.get("idx", -1))
        except (TypeError, ValueError):
            idx = -1
        k = _coerce_int(payload.get("k"), 15, 15, 20)
        alvo = _coerce_int(payload.get("qtd"), 10, 1, 5000)
        troca_n = _coerce_int(payload.get("troca_n"), 3, 1, 6)
        trocar_blocos = bool(payload.get("trocar_blocos", True))
        blocos_raw = payload.get("blocos") or []
        if isinstance(blocos_raw, str):
            blocos = parse_blocos(blocos_raw)
        else:
            blocos = [int(b) for b in blocos_raw if str(b).isdigit() and int(b) > 0]
        fixas = normalizar_dezenas(payload.get("fixas", []))
        resumo, header, linhas, jogos, custo, msg = simular_inteligente(
            concursos_ids=concursos,
            idx=idx,
            alvo=alvo,
            k=k,
            blocos=blocos if blocos else None,
            trocar_blocos=trocar_blocos,
            troca_n=troca_n,
            fixas=fixas if fixas else None,
        )
        if msg:
            self._send_json({"error": msg}, status=400)
            return
        self._send_json(
            {"resumo": resumo, "header": header, "linhas": linhas, "jogos": jogos, "custo": custo}
        )

    def _handle_simulador_fixas(self, payload):
        concursos = obter_concursos_com_ids(DB_PATH) or []
        try:
            idx = int(payload.get("idx", -1))
        except (TypeError, ValueError):
            idx = -1
        k = _coerce_int(payload.get("k"), 15, 15, 19)
        alvo = _coerce_int(payload.get("qtd"), 10, 1, 5000)
        blocos_raw = payload.get("blocos") or []
        if isinstance(blocos_raw, str):
            blocos = parse_blocos(blocos_raw)
        else:
            blocos = [int(b) for b in blocos_raw if str(b).isdigit() and int(b) > 0]
        resumo, header, linhas, jogos, custo, msg = simular_fixas(
            concursos_ids=concursos,
            idx=idx,
            alvo=alvo,
            k=k,
            blocos=blocos if blocos else None,
        )
        if msg:
            self._send_json({"error": msg}, status=400)
            return
        self._send_json(
            {"resumo": resumo, "header": header, "linhas": linhas, "jogos": jogos, "custo": custo}
        )

    def _handle_simulador_ia(self, payload):
        concursos = obter_concursos_com_ids(DB_PATH) or []
        try:
            idx = int(payload.get("idx", -1))
        except (TypeError, ValueError):
            idx = -1
        alvo = _coerce_int(payload.get("qtd"), 10, 1, 5000)
        provider = str(payload.get("provider") or "openai").strip().lower()
        api_key = str(payload.get("api_key") or "").strip()
        model = str(payload.get("model") or "").strip()
        try:
            temperature = float(payload.get("temperature", 0.7))
        except (TypeError, ValueError):
            temperature = 0.7
        extra = str(payload.get("extra") or "").strip()
        learn_mode = bool(payload.get("learn_mode", False))
        resumo, linhas, jogos, custo, msg = simular_ia(
            concursos_ids=concursos,
            idx=idx,
            alvo=alvo,
            provider=provider,
            api_key=api_key,
            model=model,
            temperature=temperature,
            extra=extra,
            learn_mode=learn_mode,
        )
        if msg:
            self._send_json({"error": msg}, status=400)
            return
        self._send_json({"resumo": resumo, "linhas": linhas, "jogos": jogos, "custo": custo})

    def _handle_fixas_stats(self, payload):
        janela = _coerce_int(payload.get("janela"), 7, 3, 60)
        concursos = obter_concursos_com_ids(DB_PATH) or []
        if not concursos:
            self._send_json({"rows": [], "total": 0, "ultimo": None})
            return
        try:
            idx = int(payload.get("idx", -1))
        except (TypeError, ValueError):
            idx = -1
        if 0 <= idx < len(concursos):
            concursos = concursos[: idx + 1]
        freq_total, freq_janela, atraso = fixas_calcular_stats(concursos, janela)
        rows = []
        for n in range(1, 26):
            rows.append(
                {
                    "num": n,
                    "freq_janela": freq_janela.get(n, 0),
                    "freq_total": freq_total.get(n, 0),
                    "atraso": atraso.get(n, 0),
                    "paridade": "Par" if n % 2 == 0 else "Impar",
                }
            )
        ultimo_id = concursos[-1][0] if concursos else None
        self._send_json({"rows": rows, "total": len(concursos), "ultimo": ultimo_id})

    def _handle_fixas_sugerir(self, payload):
        janela = _coerce_int(payload.get("janela"), 7, 3, 60)
        qtd = _coerce_int(payload.get("qtd"), 8, 1, 8)
        concursos = obter_concursos_com_ids(DB_PATH) or []
        try:
            idx = int(payload.get("idx", -1))
        except (TypeError, ValueError):
            idx = -1
        if 0 <= idx < len(concursos):
            concursos = concursos[: idx + 1]
        sorteadas, rank_s, rank_n, _, _ = fixas_rank_candidatos(concursos, janela)
        if not rank_s or not rank_n:
            self._send_json({"error": "Dados insuficientes para sugerir."}, status=400)
            return
        jogos, info = fixas_build_batch(0, rank_s, rank_n, fix_total=qtd)
        picks = sorted(info["fix_s"] + info["fix_n"])
        self._send_json({"picks": picks, "info": info, "jogos": jogos})

    def _handle_fixas_gerar(self, payload):
        janela = _coerce_int(payload.get("janela"), 7, 3, 60)
        k = _coerce_int(payload.get("k"), 15, 15, 17)
        alvo = _coerce_int(payload.get("qtd"), 10, 1, 5000)
        blocos_raw = payload.get("blocos") or []
        if isinstance(blocos_raw, str):
            blocos = parse_blocos(blocos_raw)
        else:
            blocos = [int(b) for b in blocos_raw if str(b).isdigit() and int(b) > 0]
        fixas = normalizar_dezenas(payload.get("fixas", []))
        concursos = obter_concursos_com_ids(DB_PATH) or []
        try:
            idx = int(payload.get("idx", -1))
        except (TypeError, ValueError):
            idx = -1
        if 0 <= idx < len(concursos):
            concursos = concursos[: idx + 1]
        header, linhas, jogos, msg = gerar_fixas_jogos(
            concursos_ids=concursos,
            alvo=alvo,
            k=k,
            blocos=blocos if blocos else None,
            fixas_manuais=fixas if fixas else None,
            janela=janela,
        )
        if msg:
            self._send_json({"error": msg}, status=400)
            return
        custo = calcular_custo(len(jogos), k)
        self._send_json({"header": header, "linhas": linhas, "jogos": jogos, "custo": custo})

    def _handle_db_stats(self, payload):
        total = qtd_concursos_no_banco(DB_PATH)
        ultimo_id = obter_ultimo_concurso_id(DB_PATH)
        self._send_json({"total": total, "ultimo": ultimo_id, "db_path": DB_PATH})

    def _handle_db_update(self, payload):
        try:
            added = baixar_concursos_e_salvar(DB_PATH)
            total = qtd_concursos_no_banco(DB_PATH)
            ultimo_id = obter_ultimo_concurso_id(DB_PATH)
        except Exception as exc:
            self._send_json({"error": f"Falha ao atualizar: {exc}"}, status=500)
            return
        self._send_json({"added": added, "total": total, "ultimo": ultimo_id})

    def _handle_db_delete_last(self, payload):
        try:
            deleted = apagar_ultimo_concurso(DB_PATH)
        except Exception as exc:
            self._send_json({"error": f"Falha ao apagar: {exc}"}, status=500)
            return
        self._send_json({"deleted": deleted})

    def _handle_insights(self, payload):
        janela = _coerce_int(payload.get("janela"), 7, 1, 40)
        mortos = obter_numeros_mortos(DB_PATH, ultimos_n=4)
        quentes = get_numeros_quentes(DB_PATH, janela=janela, top=7)
        frios = get_numeros_frios(DB_PATH, janela=janela, top=7)
        ultimo = obter_ultimo_concurso(DB_PATH) or []
        self._send_json(
            {"mortos": mortos, "quentes": quentes, "frios": frios, "ultimo": ultimo}
        )

    def _handle_corrigidor_concursos(self, payload):
        atualizar = bool(payload.get("atualizar"))
        try:
            criar_banco(DB_PATH)
            added = 0
            if atualizar or qtd_concursos_no_banco(DB_PATH) == 0:
                added = baixar_concursos_e_salvar(DB_PATH)
            concursos = obter_concursos_com_ids(DB_PATH) or []
            ids = [cid for cid, _ in concursos]
            concs = [nums for _, nums in concursos]
            self._send_json({"ids": ids, "dezenas": concs, "added": added})
        except Exception as exc:
            self._send_json({"error": f"Falha ao baixar concursos: {exc}"}, status=500)

    def _handle_corrigidor_sortear(self, payload):
        seed = _coerce_int(payload.get("seed"), 0, 0, 999999)
        rng = random.Random(seed)
        resultado = sorted(rng.sample(range(1, 26), 15))
        self._send_json({"resultado": resultado})

    def _handle_corrigidor_corrigir(self, payload):
        resultado = _unique_sorted(payload.get("resultado", []), 1, 25)
        apostas_raw = payload.get("apostas", [])
        apostas = []
        for jogo in apostas_raw or []:
            nums = _unique_sorted(jogo, 1, 25)
            if 15 <= len(nums) <= 19:
                apostas.append(nums)
        if len(resultado) != 15:
            self._send_json({"error": "Resultado invalido para lotofacil."}, status=400)
            return
        if not apostas:
            self._send_json({"error": "Nenhuma aposta valida."}, status=400)
            return

        rows, resumo_lines, copy_text = _corrigir_lotofacil(apostas, resultado)
        self._send_json(
            {"rows": rows, "resumo": resumo_lines, "copy_text": copy_text, "resultado": resultado}
        )

    def _handle_premios_get(self, payload):
        premios = get_premios_config()
        self._send_json({"premios": premios})

    def _handle_premios_set(self, payload):
        premios_raw = payload.get("premios", {})
        if not isinstance(premios_raw, dict):
            self._send_json({"error": "Premios invalidos."}, status=400)
            return
        clean = {}
        for k in DEFAULT_PREMIOS.keys():
            val = premios_raw.get(str(k), premios_raw.get(k))
            clean[k] = val
        premios = set_premios_config(clean)
        self._send_json({"premios": premios})


def run(host: Optional[str] = None, port: Optional[int] = None):
    criar_banco(DB_PATH)
    host = host or os.environ.get("WMPOP_HOST", "0.0.0.0")
    if port is None:
        port_env = os.environ.get("WMPOP_PORT")
        port = int(port_env) if port_env and port_env.isdigit() else 8000
    server = ThreadingHTTPServer((host, port), WMPOPHandler)
    print(f"WMPOP web local em http://{host}:{port} (use o IP da maquina na rede)")
    server.serve_forever()


if __name__ == "__main__":
    run()



