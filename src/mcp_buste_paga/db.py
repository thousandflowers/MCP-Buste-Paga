from __future__ import annotations

import csv
import pathlib
import sqlite3
from decimal import Decimal

from .models import FooterData, HeaderData, ParsedPayslip, VoceCorpoBusta

DEFAULT_DB_PATH = pathlib.Path.home() / ".mcp-buste-paga" / "buste_paga.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS aziende (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    codice_fiscale TEXT UNIQUE NOT NULL,
    pos_inps TEXT,
    pos_inail TEXT
);

CREATE TABLE IF NOT EXISTS dipendenti (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    codice TEXT NOT NULL,
    nome TEXT NOT NULL,
    cognome TEXT NOT NULL,
    codice_fiscale TEXT UNIQUE NOT NULL,
    data_nascita TEXT,
    data_assunzione TEXT,
    qualifica TEXT,
    livello TEXT,
    contratto_codice TEXT,
    contratto_nome TEXT,
    azienda_id INTEGER NOT NULL REFERENCES aziende(id)
);

CREATE TABLE IF NOT EXISTS buste_paga (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dipendente_id INTEGER NOT NULL REFERENCES dipendenti(id),
    mese INTEGER NOT NULL,
    anno INTEGER NOT NULL,
    elementi_retributivi_totale REAL,
    totale_competenze REAL,
    totale_ritenute REAL,
    arr_precedente REAL,
    arr_attuale REAL,
    netto_a_pagare REAL,
    gg_detr INTEGER,
    fonte_azi REAL,
    banca_ore REAL,
    imp_fiscale REAL,
    impos_lorda REAL,
    detr_godute REAL,
    impos_netta REAL,
    fdo_tfr_ap REAL,
    fdo_tfr_a REAL,
    lordo_anno REAL,
    inps_anno REAL,
    iban TEXT,
    pdf_sha256 TEXT UNIQUE NOT NULL,
    pdf_filename TEXT,
    is_valid BOOLEAN DEFAULT 0,
    UNIQUE(dipendente_id, mese, anno)
);

CREATE TABLE IF NOT EXISTS voci_corpo_busta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    busta_id INTEGER NOT NULL REFERENCES buste_paga(id),
    riga_ordine INTEGER NOT NULL,
    assoggettamento TEXT,
    codice_voce TEXT NOT NULL,
    descrizione TEXT NOT NULL,
    ore_gg_num_perc REAL,
    dato_base REAL,
    dato_figurativo REAL,
    competenze REAL,
    ritenute REAL
);

CREATE INDEX IF NOT EXISTS idx_buste_paga_anno_mese ON buste_paga(anno, mese);
CREATE INDEX IF NOT EXISTS idx_voci_codice ON voci_corpo_busta(codice_voce);
CREATE INDEX IF NOT EXISTS idx_voci_descrizione ON voci_corpo_busta(descrizione);
"""


def _dec(v: Decimal | None) -> float | None:
    return float(v) if v is not None else None


def init_db(db_path: pathlib.Path | None = None) -> sqlite3.Connection:
    path = db_path or DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    return conn


def upsert_azienda(conn: sqlite3.Connection, header: HeaderData) -> int:
    conn.execute(
        "INSERT OR IGNORE INTO aziende (nome, codice_fiscale, pos_inps, pos_inail) VALUES (?, ?, ?, ?)",
        (header.azienda_nome, header.azienda_cf, header.pos_inps, header.pos_inail),
    )
    row = conn.execute(
        "SELECT id FROM aziende WHERE codice_fiscale = ?", (header.azienda_cf,)
    ).fetchone()
    return row["id"]


def upsert_dipendente(
    conn: sqlite3.Connection, header: HeaderData, azienda_id: int
) -> int:
    conn.execute(
        """INSERT OR IGNORE INTO dipendenti
        (codice, nome, cognome, codice_fiscale, data_nascita, data_assunzione,
         qualifica, livello, contratto_codice, contratto_nome, azienda_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            header.dipendente_codice,
            header.dipendente_nome,
            header.dipendente_cognome,
            header.dipendente_cf,
            header.data_nascita,
            header.data_assunzione,
            header.qualifica,
            header.livello,
            header.contratto_codice,
            header.contratto_nome,
            azienda_id,
        ),
    )
    row = conn.execute(
        "SELECT id FROM dipendenti WHERE codice_fiscale = ?", (header.dipendente_cf,)
    ).fetchone()
    return row["id"]


def insert_busta(
    conn: sqlite3.Connection,
    payslip: ParsedPayslip,
    dipendente_id: int,
    filename: str,
) -> int | None:
    """Insert a payslip. Returns busta_id, or None if duplicate (SHA or month)."""
    f = payslip.footer
    try:
        cur = conn.execute(
            """INSERT INTO buste_paga
            (dipendente_id, mese, anno, elementi_retributivi_totale,
             totale_competenze, totale_ritenute, arr_precedente, arr_attuale,
             netto_a_pagare, gg_detr, fonte_azi, banca_ore,
             imp_fiscale, impos_lorda, detr_godute, impos_netta,
             fdo_tfr_ap, fdo_tfr_a, lordo_anno, inps_anno,
             iban, pdf_sha256, pdf_filename, is_valid)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                dipendente_id,
                payslip.header.mese,
                payslip.header.anno,
                _dec(payslip.header.elementi_retributivi_totale),
                _dec(f.totale_competenze) if f else None,
                _dec(f.totale_ritenute) if f else None,
                _dec(f.arr_precedente) if f else None,
                _dec(f.arr_attuale) if f else None,
                _dec(f.netto_a_pagare) if f else None,
                f.gg_detr if f else None,
                _dec(f.fonte_azi) if f else None,
                _dec(f.banca_ore) if f else None,
                _dec(f.imp_fiscale) if f else None,
                _dec(f.impos_lorda) if f else None,
                _dec(f.detr_godute) if f else None,
                _dec(f.impos_netta) if f else None,
                _dec(f.fdo_tfr_ap) if f else None,
                _dec(f.fdo_tfr_a) if f else None,
                _dec(f.lordo_anno) if f else None,
                _dec(f.inps_anno) if f else None,
                f.iban if f else None,
                payslip.sha256,
                filename,
                payslip.is_valid,
            ),
        )
        return cur.lastrowid
    except sqlite3.IntegrityError:
        return None


def insert_voci(
    conn: sqlite3.Connection, busta_id: int, voci: list[VoceCorpoBusta]
) -> None:
    for i, v in enumerate(voci):
        conn.execute(
            """INSERT INTO voci_corpo_busta
            (busta_id, riga_ordine, assoggettamento, codice_voce, descrizione,
             ore_gg_num_perc, dato_base, dato_figurativo, competenze, ritenute)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                busta_id,
                i,
                v.assoggettamento,
                v.codice_voce,
                v.descrizione,
                _dec(v.ore_gg_num_perc),
                _dec(v.dato_base),
                _dec(v.dato_figurativo),
                _dec(v.competenze),
                _dec(v.ritenute),
            ),
        )


# ── Query functions ──────────────────────────────────────────────────────────


def _resolve_dipendente(
    conn: sqlite3.Connection, dipendente_id: int | None = None
) -> int | None:
    """Pick the employee to scope a query to.

    One employee in the archive -> transparent (returns it). Several -> raises
    unless an explicit id is given, so tools never silently mix two people.
    """
    if dipendente_id is not None:
        return dipendente_id
    ids = [r[0] for r in conn.execute(
        "SELECT DISTINCT dipendente_id FROM buste_paga").fetchall()]
    if len(ids) == 1:
        return ids[0]
    if not ids:
        return None
    raise ValueError(
        f"Più dipendenti in archivio ({len(ids)}): specifica dipendente_id "
        "(usa list_employees per gli id)."
    )


def list_employees(conn: sqlite3.Connection) -> list[dict]:
    """All employees with payslip counts — for picking a dipendente_id."""
    return [
        dict(r) for r in conn.execute(
            """SELECT d.id, d.codice, d.nome, d.cognome, d.codice_fiscale,
                      a.nome AS azienda,
                      (SELECT COUNT(*) FROM buste_paga WHERE dipendente_id = d.id) AS num_buste
               FROM dipendenti d JOIN aziende a ON d.azienda_id = a.id
               ORDER BY d.id"""
        ).fetchall()
    ]


def get_employee_info(
    conn: sqlite3.Connection, dipendente_id: int | None = None
) -> dict | None:
    did = _resolve_dipendente(conn, dipendente_id)
    row = conn.execute(
        """SELECT d.*, a.nome AS azienda_nome, a.codice_fiscale AS azienda_cf,
                  a.pos_inps, a.pos_inail,
                  (SELECT COUNT(*) FROM buste_paga WHERE dipendente_id = d.id) AS num_buste,
                  (SELECT MIN(anno * 100 + mese) FROM buste_paga WHERE dipendente_id = d.id) AS first_period,
                  (SELECT MAX(anno * 100 + mese) FROM buste_paga WHERE dipendente_id = d.id) AS last_period
           FROM dipendenti d JOIN aziende a ON d.azienda_id = a.id
           WHERE d.id = ? LIMIT 1""",
        (did,),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    fp = d.pop("first_period", None)
    lp = d.pop("last_period", None)
    if fp:
        d["first_period"] = f"{fp % 100:02d}/{fp // 100}"
    if lp:
        d["last_period"] = f"{lp % 100:02d}/{lp // 100}"
    return d


def get_salary_history(
    conn: sqlite3.Connection, year: int | None = None, limit: int = 12,
    dipendente_id: int | None = None,
) -> list[dict]:
    did = _resolve_dipendente(conn, dipendente_id)
    sql = """SELECT mese, anno, elementi_retributivi_totale, totale_competenze,
                    totale_ritenute, netto_a_pagare, lordo_anno, is_valid
             FROM buste_paga WHERE dipendente_id = ?"""
    params: list = [did]
    if year:
        sql += " AND anno = ?"
        params.append(year)
    sql += " ORDER BY anno DESC, mese DESC LIMIT ?"
    params.append(limit)
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_payslip_details(
    conn: sqlite3.Connection, mese: int, anno: int,
    dipendente_id: int | None = None,
) -> dict | None:
    did = _resolve_dipendente(conn, dipendente_id)
    busta = conn.execute(
        "SELECT * FROM buste_paga WHERE mese = ? AND anno = ? AND dipendente_id = ?",
        (mese, anno, did),
    ).fetchone()
    if not busta:
        return None
    busta_dict = dict(busta)
    voci = conn.execute(
        """SELECT assoggettamento, codice_voce, descrizione,
                  ore_gg_num_perc, dato_base, dato_figurativo,
                  competenze, ritenute
           FROM voci_corpo_busta WHERE busta_id = ? ORDER BY riga_ordine""",
        (busta_dict["id"],),
    ).fetchall()
    busta_dict["voci"] = [dict(v) for v in voci]
    return busta_dict


def search_items(
    conn: sqlite3.Connection,
    keyword: str,
    start_year: int | None = None,
    end_year: int | None = None,
    dipendente_id: int | None = None,
) -> dict:
    did = _resolve_dipendente(conn, dipendente_id)
    sql = """SELECT b.mese, b.anno, v.codice_voce, v.descrizione,
                    SUM(v.competenze) AS tot_competenze,
                    SUM(v.ritenute) AS tot_ritenute,
                    COUNT(*) AS occurrenze
             FROM voci_corpo_busta v
             JOIN buste_paga b ON v.busta_id = b.id
             WHERE b.dipendente_id = ? AND v.descrizione LIKE ?"""
    params: list = [did, f"%{keyword}%"]
    if start_year:
        sql += " AND b.anno >= ?"
        params.append(start_year)
    if end_year:
        sql += " AND b.anno <= ?"
        params.append(end_year)
    sql += " GROUP BY b.anno, b.mese, v.codice_voce, v.descrizione ORDER BY b.anno DESC, b.mese DESC"

    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

    grand_competenze = sum(r["tot_competenze"] or 0 for r in rows)
    grand_ritenute = sum(r["tot_ritenute"] or 0 for r in rows)

    return {
        "keyword": keyword,
        "results": rows,
        "grand_total_competenze": grand_competenze,
        "grand_total_ritenute": grand_ritenute,
    }


# ── Aggregation / analysis (deterministic, INAZ data) ─────────────────────────


def get_annual_summary(
    conn: sqlite3.Connection, anno: int, dipendente_id: int | None = None
) -> dict:
    did = _resolve_dipendente(conn, dipendente_id)
    rows = [
        dict(r) for r in conn.execute(
            """SELECT mese, netto_a_pagare, totale_competenze, totale_ritenute
               FROM buste_paga WHERE anno = ? AND dipendente_id = ? ORDER BY mese""",
            (anno, did),
        ).fetchall()
    ]
    if not rows:
        return {"anno": anno, "months": 0}

    def _sum(key: str) -> float:
        return round(sum(r[key] for r in rows if r[key] is not None), 2)

    netti = [(r["mese"], r["netto_a_pagare"]) for r in rows if r["netto_a_pagare"] is not None]
    return {
        "anno": anno,
        "months": len(rows),
        "tot_netto": _sum("netto_a_pagare"),
        "tot_competenze": _sum("totale_competenze"),
        "tot_ritenute": _sum("totale_ritenute"),
        "avg_netto": round(_sum("netto_a_pagare") / len(netti), 2) if netti else None,
        "min_netto": min(netti, key=lambda x: x[1]) if netti else None,
        "max_netto": max(netti, key=lambda x: x[1]) if netti else None,
    }


def get_tax_summary(
    conn: sqlite3.Connection, anno: int, dipendente_id: int | None = None
) -> dict:
    did = _resolve_dipendente(conn, dipendente_id)
    b = conn.execute(
        """SELECT SUM(impos_netta) AS irpef_netta, SUM(impos_lorda) AS irpef_lorda,
                  MAX(lordo_anno) AS lordo_anno, MAX(inps_anno) AS inps_anno,
                  SUM(totale_competenze) AS competenze
           FROM buste_paga WHERE anno = ? AND dipendente_id = ?""",
        (anno, did),
    ).fetchone()
    # Addizionali: data-driven via description (Add.Reg / Add.Com / Acconto Add.),
    # not a hardcoded code list.
    add = conn.execute(
        """SELECT SUM(v.ritenute) AS tot FROM voci_corpo_busta v
           JOIN buste_paga b ON v.busta_id = b.id
           WHERE b.anno = ? AND b.dipendente_id = ? AND v.descrizione LIKE '%Add.%'""",
        (anno, did),
    ).fetchone()
    d = dict(b) if b else {}
    d["anno"] = anno
    d["addizionali"] = round(add["tot"], 2) if add and add["tot"] is not None else 0.0
    lordo = d.get("lordo_anno") or d.get("competenze")
    irpef = d.get("irpef_netta")
    d["aliquota_irpef_effettiva_pct"] = (
        round(irpef / lordo * 100, 2) if irpef and lordo else None
    )
    return d


def list_anomalies(
    conn: sqlite3.Connection, dipendente_id: int | None = None
) -> list[dict]:
    """Payslips that failed the parse checksum (is_valid = 0)."""
    did = _resolve_dipendente(conn, dipendente_id)
    return [
        dict(r) for r in conn.execute(
            """SELECT mese, anno, netto_a_pagare, pdf_filename
               FROM buste_paga WHERE is_valid = 0 AND dipendente_id = ?
               ORDER BY anno DESC, mese DESC""",
            (did,),
        ).fetchall()
    ]


def list_periods(
    conn: sqlite3.Connection, dipendente_id: int | None = None
) -> dict:
    """Months/years present in the DB, plus missing months per year."""
    did = _resolve_dipendente(conn, dipendente_id)
    rows = [
        dict(r) for r in conn.execute(
            "SELECT anno, mese FROM buste_paga WHERE dipendente_id = ? ORDER BY anno, mese",
            (did,),
        ).fetchall()
    ]
    by_year: dict[int, list[int]] = {}
    for r in rows:
        by_year.setdefault(r["anno"], []).append(r["mese"])
    missing = {y: [m for m in range(1, 13) if m not in months] for y, months in by_year.items()}
    return {"periods": rows, "count": len(rows), "missing_months": missing}


def compare_payslips(
    conn: sqlite3.Connection, mese1: int, anno1: int, mese2: int, anno2: int,
    dipendente_id: int | None = None,
) -> dict:
    """Raw side-by-side of master fields for two months, with B−A delta."""
    did = _resolve_dipendente(conn, dipendente_id)
    fields = [
        "elementi_retributivi_totale", "totale_competenze",
        "totale_ritenute", "netto_a_pagare", "impos_netta",
    ]

    def _one(m: int, a: int) -> dict | None:
        r = conn.execute(
            "SELECT * FROM buste_paga WHERE mese = ? AND anno = ? AND dipendente_id = ?",
            (m, a, did),
        ).fetchone()
        return dict(r) if r else None

    p1, p2 = _one(mese1, anno1), _one(mese2, anno2)
    if not p1 or not p2:
        return {"error": "one of the two payslips does not exist"}
    return {
        "a": f"{mese1:02d}/{anno1}",
        "b": f"{mese2:02d}/{anno2}",
        "values_a": {f: p1[f] for f in fields},
        "values_b": {f: p2[f] for f in fields},
        "delta_b_minus_a": {
            f: round((p2[f] or 0) - (p1[f] or 0), 2) for f in fields
        },
    }


def top_voci(
    conn: sqlite3.Connection, anno: int, limit: int = 10,
    dipendente_id: int | None = None,
) -> list[dict]:
    """Largest line items of a year by total competenze."""
    did = _resolve_dipendente(conn, dipendente_id)
    return [
        dict(r) for r in conn.execute(
            """SELECT v.codice_voce, v.descrizione,
                      SUM(v.competenze) AS tot_competenze,
                      SUM(v.ritenute) AS tot_ritenute
               FROM voci_corpo_busta v JOIN buste_paga b ON v.busta_id = b.id
               WHERE b.anno = ? AND b.dipendente_id = ?
               GROUP BY v.codice_voce, v.descrizione
               ORDER BY COALESCE(SUM(v.competenze), 0) DESC LIMIT ?""",
            (anno, did, limit),
        ).fetchall()
    ]


def get_tfr_status(
    conn: sqlite3.Connection, dipendente_id: int | None = None
) -> dict:
    """Latest TFR fund balance (most recent payslip)."""
    did = _resolve_dipendente(conn, dipendente_id)
    r = conn.execute(
        """SELECT mese, anno, fdo_tfr_a, fdo_tfr_ap FROM buste_paga
           WHERE dipendente_id = ? ORDER BY anno DESC, mese DESC LIMIT 1""",
        (did,),
    ).fetchone()
    return dict(r) if r else {"error": "no data"}


def export_csv(conn: sqlite3.Connection, out_dir: str) -> dict:
    """Dump all four tables to CSV files in out_dir."""
    p = pathlib.Path(out_dir).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    written: dict[str, int] = {}
    for table in ("aziende", "dipendenti", "buste_paga", "voci_corpo_busta"):
        rows = [dict(r) for r in conn.execute(f"SELECT * FROM {table}").fetchall()]
        with open(p / f"{table}.csv", "w", newline="") as f:
            if rows:
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)
        written[table] = len(rows)
    return {"out_dir": str(p), "rows": written}


# ── Mutations (destructive — callers must require explicit confirmation) ───────


def delete_payslip(conn: sqlite3.Connection, mese: int, anno: int) -> int:
    """Delete a payslip and its line items. Returns 1 if deleted, 0 if absent."""
    busta = conn.execute(
        "SELECT id FROM buste_paga WHERE mese = ? AND anno = ?", (mese, anno)
    ).fetchone()
    if not busta:
        return 0
    conn.execute("DELETE FROM voci_corpo_busta WHERE busta_id = ?", (busta["id"],))
    conn.execute("DELETE FROM buste_paga WHERE id = ?", (busta["id"],))
    conn.commit()
    return 1


def reset_database(conn: sqlite3.Connection) -> dict:
    """Wipe all rows from every table. Returns the per-table deleted counts."""
    counts: dict[str, int] = {}
    for table in ("voci_corpo_busta", "buste_paga", "dipendenti", "aziende"):
        counts[table] = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"]
        conn.execute(f"DELETE FROM {table}")
    conn.commit()
    return {"deleted": counts}


def correct_payslip_field(
    conn: sqlite3.Connection, mese: int, anno: int, campo: str, valore: float,
    dipendente_id: int | None = None,
) -> int:
    """Overwrite one numeric field of a payslip master record. Returns rows changed.

    `campo` is validated against the real table columns (PRAGMA), so it is safe
    to interpolate; protected columns can't be touched. is_valid is NOT
    recomputed — re-run verify after correcting.
    """
    did = _resolve_dipendente(conn, dipendente_id)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(buste_paga)")}
    protected = {"id", "dipendente_id", "pdf_sha256", "pdf_filename"}
    if campo not in cols or campo in protected:
        raise ValueError(f"campo non aggiornabile: {campo}")
    cur = conn.execute(
        f"UPDATE buste_paga SET {campo} = ? WHERE mese = ? AND anno = ? AND dipendente_id = ?",
        (valore, mese, anno, did),
    )
    conn.commit()
    return cur.rowcount


# ── Abstract command: read-only ad-hoc SQL (composable analysis) ──────────────


def run_query(
    db_path: pathlib.Path | None, sql: str, max_rows: int = 200
) -> dict:
    """Run ONE read-only SELECT/WITH query and return the rows.

    Security: only a single SELECT/WITH statement is accepted, and the
    connection is opened read-only (mode=ro), so writes are impossible at the
    SQLite level regardless of the SQL. Results are capped at max_rows.
    """
    stmt = sql.strip().rstrip(";").strip()
    low = stmt.lower()
    if not (low.startswith("select") or low.startswith("with")):
        raise ValueError("Only read-only SELECT/WITH queries are allowed.")
    if ";" in stmt:
        raise ValueError("Only a single statement is allowed.")

    path = db_path or DEFAULT_DB_PATH
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(stmt)
        fetched = [dict(r) for r in cur.fetchmany(max_rows + 1)]
    finally:
        conn.close()
    truncated = len(fetched) > max_rows
    return {"rows": fetched[:max_rows], "row_count": min(len(fetched), max_rows),
            "truncated": truncated}


def _self_check() -> None:
    import tempfile

    tmp = pathlib.Path(tempfile.mkdtemp()) / "t.db"
    conn = init_db(tmp)
    conn.execute("INSERT INTO aziende (nome, codice_fiscale) VALUES ('X', '12345678901')")
    conn.execute(
        "INSERT INTO dipendenti (codice, nome, cognome, codice_fiscale, azienda_id)"
        " VALUES ('1', 'A', 'B', 'RSSMRA80A01H501U', 1)"
    )
    cols = ("dipendente_id, mese, anno, totale_competenze, totale_ritenute, netto_a_pagare,"
            " impos_netta, lordo_anno, fdo_tfr_a, arr_attuale, arr_precedente, pdf_sha256, is_valid")
    conn.execute(f"INSERT INTO buste_paga ({cols}) VALUES (1,1,2025,2000,500,1500,300,2000,150,0,0,'h1',1)")
    conn.execute(f"INSERT INTO buste_paga ({cols}) VALUES (1,2,2025,2200,600,1600,320,4200,300,0,0,'h2',0)")
    conn.execute(
        "INSERT INTO voci_corpo_busta (busta_id, riga_ordine, codice_voce, descrizione, competenze, ritenute)"
        " VALUES (1,0,'H06','Add.Reg.Comp. rata',NULL,12.5)"
    )
    conn.execute(
        "INSERT INTO voci_corpo_busta (busta_id, riga_ordine, codice_voce, descrizione, competenze, ritenute)"
        " VALUES (1,1,'001','Paga base',2000,NULL)"
    )
    conn.commit()

    q = run_query(tmp, "SELECT COUNT(*) AS c FROM buste_paga")
    assert q["rows"][0]["c"] == 2, q
    for bad in ("DELETE FROM buste_paga", "SELECT 1; DROP TABLE aziende"):
        try:
            run_query(tmp, bad)
            raise AssertionError(f"query should have been rejected: {bad}")
        except ValueError:
            pass

    s = get_annual_summary(conn, 2025)
    assert s["months"] == 2 and s["tot_netto"] == 3100, s
    assert len(list_anomalies(conn)) == 1, "should find 1 invalid"
    per = list_periods(conn)
    assert per["count"] == 2 and 3 in per["missing_months"][2025], per
    assert get_tax_summary(conn, 2025)["addizionali"] == 12.5
    assert top_voci(conn, 2025, 5)[0]["codice_voce"] == "001"
    assert get_tfr_status(conn)["fdo_tfr_a"] == 300
    assert compare_payslips(conn, 1, 2025, 2, 2025)["delta_b_minus_a"]["netto_a_pagare"] == 100
    assert delete_payslip(conn, 2, 2025) == 1
    assert len(list_anomalies(conn)) == 0, "deleted the invalid one"
    reset_database(conn)
    assert get_annual_summary(conn, 2025)["months"] == 0
    conn.close()
    # multi-employee guard + field correction
    import tempfile as _tf
    tmp2 = pathlib.Path(_tf.mkdtemp()) / "m.db"
    c2 = init_db(tmp2)
    c2.execute("INSERT INTO aziende (nome, codice_fiscale) VALUES ('X', '12345678901')")
    c2.execute("INSERT INTO dipendenti (codice, nome, cognome, codice_fiscale, azienda_id) VALUES ('1','A','B','CF1',1)")
    c2.execute("INSERT INTO dipendenti (codice, nome, cognome, codice_fiscale, azienda_id) VALUES ('2','C','D','CF2',1)")
    c2.execute(f"INSERT INTO buste_paga ({cols}) VALUES (1,5,2025,1,1,1,0,0,0,0,0,'x1',1)")
    c2.execute(f"INSERT INTO buste_paga ({cols}) VALUES (2,5,2025,2,2,2,0,0,0,0,0,'x2',1)")
    c2.commit()
    assert len(list_employees(c2)) == 2
    try:
        get_payslip_details(c2, 5, 2025)
        raise AssertionError("should require dipendente_id with 2 employees")
    except ValueError:
        pass
    assert get_payslip_details(c2, 5, 2025, dipendente_id=2)["netto_a_pagare"] == 2
    assert correct_payslip_field(c2, 5, 2025, "netto_a_pagare", 99.0, dipendente_id=1) == 1
    assert get_payslip_details(c2, 5, 2025, dipendente_id=1)["netto_a_pagare"] == 99.0
    try:
        correct_payslip_field(c2, 5, 2025, "id", 7, dipendente_id=1)
        raise AssertionError("should reject protected column")
    except ValueError:
        pass
    c2.close()
    print("db self-check OK")


if __name__ == "__main__":
    _self_check()
