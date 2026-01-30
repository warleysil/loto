# core_loto.py (versão revisada)
from __future__ import annotations
import os
import re
import math
import random
import json
import sqlite3
import requests
from datetime import datetime
from typing import List, Tuple, Dict, Optional, Any
from contextlib import closing
from requests.adapters import HTTPAdapter, Retry

# =====================
# Config & Caminhos
# =====================
PASTA_BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(PASTA_BASE, "lotofacil.sqlite")

# cache simples em memória (invalidado quando inserimos novos concursos)
_CONCURSOS_CACHE: Optional[List[List[int]]] = None

# =====================
# Helpers SQLite
# =====================
def _connect(db_path: str = DB_PATH) -> sqlite3.Connection:
    """Abre conexão com PRAGMAs de desempenho seguras para desktop."""
    conn = sqlite3.connect(db_path)
    with closing(conn.cursor()) as c:
        c.execute("PRAGMA journal_mode=WAL;")
        c.execute("PRAGMA synchronous=NORMAL;")
        c.execute("PRAGMA temp_store=MEMORY;")
    return conn

def criar_banco(db_path: str = DB_PATH) -> None:
    """Cria a tabela resultados se não existir."""
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    with _connect(db_path) as conn, closing(conn.cursor()) as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS resultados (
                concurso INTEGER PRIMARY KEY,
                data     TEXT,
                dezenas  TEXT
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS jogos_salvos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                criado_em TEXT NOT NULL,
                descricao TEXT,
                dezenas INTEGER,
                qtd INTEGER,
                linhas TEXT,
                jogos_json TEXT
            )
            """
        )
        conn.commit()

def qtd_concursos_no_banco(db_path: str = DB_PATH) -> int:
    with _connect(db_path) as conn, closing(conn.cursor()) as cur:
        cur.execute("SELECT COUNT(*) FROM resultados")
        total = cur.fetchone()[0]
    return int(total or 0)


def salvar_conjunto_jogos(batch: Dict[str, Any], db_path: str = DB_PATH) -> int:
    """
    Persiste um conjunto de jogos gerados e retorna o ID atribuído.
    """
    linhas: List[str] = list(batch.get("linhas") or [])
    jogos_raw = batch.get("jogos") or []
    try:
        jogos_json = json.dumps(jogos_raw)
    except Exception:
        jogos_json = "[]"

    ts = batch.get("timestamp")
    if isinstance(ts, datetime):
        ts_text = ts.isoformat()
    else:
        ts_text = datetime.now().isoformat()

    descricao = batch.get("descricao") or ""
    dezenas = int(batch.get("dezenas") or 0)
    qtd = int(batch.get("qtd") or len(linhas))

    with _connect(db_path) as conn, closing(conn.cursor()) as cur:
        cur.execute(
            """
            INSERT INTO jogos_salvos (criado_em, descricao, dezenas, qtd, linhas, jogos_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (ts_text, descricao, dezenas, qtd, "\n".join(linhas), jogos_json),
        )
        conn.commit()
        return int(cur.lastrowid or 0)


def listar_jogos_salvos(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    """
    Retorna os conjuntos de jogos salvos para repovoar a UI.
    """
    with _connect(db_path) as conn, closing(conn.cursor()) as cur:
        cur.execute(
            """
            SELECT id, criado_em, descricao, dezenas, qtd, linhas, jogos_json
            FROM jogos_salvos
            ORDER BY id ASC
            """
        )
        rows = cur.fetchall()

    batches: List[Dict[str, Any]] = []
    for row in rows:
        batch_id, ts_txt, desc, dezenas, qtd, linhas_txt, jogos_json = row
        try:
            ts = datetime.fromisoformat(ts_txt) if ts_txt else datetime.now()
        except Exception:
            ts = datetime.now()
        linhas_list = (linhas_txt or "").splitlines()
        try:
            jogos_raw = json.loads(jogos_json or "[]")
            jogos_list = [list(map(int, j)) for j in jogos_raw if isinstance(j, (list, tuple))]
        except Exception:
            jogos_list = []
        batches.append(
            {
                "id": batch_id,
                "timestamp": ts,
                "descricao": desc or "",
                "dezenas": dezenas or 0,
                "qtd": qtd or len(linhas_list),
                "linhas": linhas_list,
                "jogos": jogos_list,
            }
        )
    return batches


def apagar_jogo_salvo(batch_id: int, db_path: str = DB_PATH) -> int:
    """Remove um conjunto salvo pelo ID. Retorna a quantidade deletada."""
    with _connect(db_path) as conn, closing(conn.cursor()) as cur:
        cur.execute("DELETE FROM jogos_salvos WHERE id = ?", (int(batch_id),))
        conn.commit()
        return cur.rowcount or 0

# =====================
# Parsing de dezenas
# =====================
_num_re = re.compile(r"\d+")

def _parse_dezenas(texto: str) -> List[int]:
    """Extrai inteiros de qualquer formato de string (ex: '01,02,...', '[1, 2, ...]')."""
    return [int(x) for x in _num_re.findall(texto or "")]

# =====================
# Leitura de concursos
# =====================
def obter_concursos(db_path: str = DB_PATH) -> List[List[int]]:
    """
    Retorna lista de concursos como listas de int:
    ex: [[1,2,...,15], [...], ...]
    Usa cache em memória até que novos concursos sejam inseridos.
    """
    global _CONCURSOS_CACHE
    if _CONCURSOS_CACHE is not None:
        return _CONCURSOS_CACHE

    with _connect(db_path) as conn, closing(conn.cursor()) as cur:
        cur.execute("SELECT dezenas FROM resultados ORDER BY concurso ASC")
        rows = [row[0] for row in cur.fetchall()]

    concursos: List[List[int]] = []
    for raw in rows:
        nums = _parse_dezenas(raw)
        if nums:
            concursos.append(nums)

    _CONCURSOS_CACHE = concursos
    return concursos

def obter_concursos_com_ids(db_path: str = DB_PATH) -> List[Tuple[int, List[int]]]:
    """
    Retorna lista de concursos como (id, dezenas).
    """
    with _connect(db_path) as conn, closing(conn.cursor()) as cur:
        cur.execute("SELECT concurso, dezenas FROM resultados ORDER BY concurso ASC")
        rows = cur.fetchall()

    concursos: List[Tuple[int, List[int]]] = []
    for cid, raw in rows:
        nums = _parse_dezenas(raw)
        if nums:
            concursos.append((int(cid), nums))
    return concursos

def obter_ultimo_concurso(db_path: str = DB_PATH) -> Optional[List[int]]:
    concursos = obter_concursos(db_path)
    return concursos[-1] if concursos else None

def obter_ultimo_concurso_set(db_path: str = DB_PATH) -> set[int]:
    ultimo = obter_ultimo_concurso(db_path)
    return set(ultimo) if ultimo else set()

def obter_ultimo_concurso_id(db_path: str = DB_PATH) -> Optional[int]:
    with _connect(db_path) as conn, closing(conn.cursor()) as cur:
        cur.execute("SELECT concurso FROM resultados ORDER BY concurso DESC LIMIT 1")
        row = cur.fetchone()
    return int(row[0]) if row and row[0] is not None else None

def apagar_ultimo_concurso(db_path: str = DB_PATH) -> Optional[int]:
    """Apaga o ultimo concurso (maior ID). Retorna o ID removido ou None."""
    global _CONCURSOS_CACHE
    ultimo_id = obter_ultimo_concurso_id(db_path)
    if ultimo_id is None:
        return None
    with _connect(db_path) as conn, closing(conn.cursor()) as cur:
        cur.execute("DELETE FROM resultados WHERE concurso = ?", (int(ultimo_id),))
        conn.commit()
    _CONCURSOS_CACHE = None
    return ultimo_id

# =====================
# Download da API (com retries)
# =====================
def _requests_session() -> requests.Session:
    s = requests.Session()
    retries = Retry(
        total=3, backoff_factor=0.8,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",)
    )
    s.mount("https://", HTTPAdapter(max_retries=retries))
    s.headers.update({"User-Agent": "WMPOP-Lotofacil/1.0"})
    return s

def baixar_concursos_e_salvar(db_path: str = DB_PATH, timeout: int = 20) -> int:
    """
    Baixa concursos via API pública e insere os NOVOS no SQLite.
    Retorna a quantidade adicionada.
    """
    url = "https://loteriascaixa-api.herokuapp.com/api/lotofacil"
    try:
        s = _requests_session()
        r = s.get(url, timeout=timeout)
        r.raise_for_status()
        concursos = r.json()
    except Exception:
        return 0

    if not concursos:
        return 0

    # Pré-processa para inserir em lote
    to_insert: List[Tuple[int, str, str]] = []
    for item in concursos:
        try:
            numero = int(item["concurso"])
            data = str(item.get("data", "") or "")
            dezenas = sorted(int(n) for n in item["dezenas"])
            dezenas_str = ",".join(map(str, dezenas))
            to_insert.append((numero, data, dezenas_str))
        except Exception:
            # ignora registros ruins e segue
            continue

    if not to_insert:
        return 0

    with _connect(db_path) as conn, closing(conn.cursor()) as cur:
        cur.execute("SELECT COUNT(*) FROM resultados")
        total_before = cur.fetchone()[0] or 0

        # Insert idempotente
        cur.executemany(
            "INSERT OR IGNORE INTO resultados (concurso, data, dezenas) VALUES (?, ?, ?)",
            to_insert
        )
        conn.commit()
        # Conta quantos realmente entraram
        cur.execute("SELECT COUNT(*) FROM resultados")
        total_after = cur.fetchone()[0] or 0

    # invalida cache de concursos
    global _CONCURSOS_CACHE
    _CONCURSOS_CACHE = None

    adicionados = int(total_after) - int(total_before)
    return adicionados if adicionados > 0 else 0

# =====================
# Estatísticas simples (mortos/quentes/frios)
# =====================
def obter_numeros_mortos(db_path: str = DB_PATH, ultimos_n: int = 4) -> List[int]:
    """
    Números que não saíram nos últimos N concursos.
    """
    concursos = obter_concursos(db_path)
    if not concursos:
        return []
    ult = concursos[-ultimos_n:] if len(concursos) >= ultimos_n else concursos
    usados: set[int] = set()
    for dezenas in ult:
        usados.update(dezenas)
    todos = set(range(1, 26))
    return sorted(list(todos - usados))

def get_numeros_quentes(db_path: str = DB_PATH, janela: int = 7, top: int = 7) -> List[int]:
    """
    Retorna apenas os Números mais frequentes nos últimos 'janela' concursos.
    Se quiser com frequência, use 'get_numeros_quentes_com_freq'.
    """
    concursos = obter_concursos(db_path)
    if not concursos:
        return []
    freq: Dict[int, int] = {}
    for dezenas in concursos[-janela:]:
        for n in dezenas:
            freq[n] = freq.get(n, 0) + 1
    topn = sorted(freq.items(), key=lambda x: (-x[1], x[0]))[:top]
    return [n for n, _ in topn]

def get_numeros_quentes_com_freq(db_path: str = DB_PATH, janela: int = 7, top: int = 7) -> List[Tuple[int,int]]:
    concursos = obter_concursos(db_path)
    if not concursos:
        return []
    freq: Dict[int, int] = {}
    for dezenas in concursos[-janela:]:
        for n in dezenas:
            freq[n] = freq.get(n, 0) + 1
    return sorted(freq.items(), key=lambda x: (-x[1], x[0]))[:top]

def get_numeros_frios(db_path: str = DB_PATH, janela: int = 7, top: int = 7) -> List[int]:
    concursos = obter_concursos(db_path)
    if not concursos:
        return []
    freq: Dict[int, int] = {n: 0 for n in range(1, 26)}
    for dezenas in concursos[-janela:]:
        for n in dezenas:
            freq[n] += 1
    topn = sorted(freq.items(), key=lambda x: (x[1], x[0]))[:top]
    return [n for n, _ in topn]

def get_numeros_frios_com_freq(db_path: str = DB_PATH, janela: int = 7, top: int = 7) -> List[Tuple[int,int]]:
    concursos = obter_concursos(db_path)
    if not concursos:
        return []
    freq: Dict[int, int] = {n: 0 for n in range(1, 26)}
    for dezenas in concursos[-janela:]:
        for n in dezenas:
            freq[n] += 1
    return sorted(freq.items(), key=lambda x: (x[1], x[0]))[:top]

# =====================
# Custos
# =====================
def calcular_custo(num_jogos: int, dezenas: int) -> float:
    tabela = {15: 3.5, 16: 56.0, 17: 476.0, 18: 2856.0, 19: 13566.0}
    return num_jogos * tabela.get(dezenas, 0.0)
