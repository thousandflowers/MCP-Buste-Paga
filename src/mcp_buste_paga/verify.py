"""Deterministic payslip verification.

The math (checksum, INPS rate, IRPEF chain, TFR, December conguaglio) is done
here in Python — NOT delegated to an LLM. A weak/local model just reads the
verdict instead of computing euros and hallucinating. Formulas ported from the
interpretation guide §6.x.
"""

from __future__ import annotations

# ponytail: tolerances from the interpretation guide; tune per real payslips.
TOL_CHECKSUM = 0.05
TOL_INPS = 0.02
TOL_IRPEF = 1.0
TOL_TFR = 0.5
TOL_CONGUAGLIO = 1.0


def _f(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) else None


def _field(vmap: dict, code: str, field: str = "dato_base") -> float:
    """Value of `field` for voce `code`, or 0.0 if absent/null (chain math)."""
    v = vmap.get(code)
    val = _f(v.get(field)) if v else None
    return val if val is not None else 0.0


def _check(name: str, ok: bool | None, detail: str) -> dict:
    status = "n/a" if ok is None else ("pass" if ok else "fail")
    return {"check": name, "status": status, "detail": detail}


def _checksum(b: dict) -> dict:
    comp, rit = _f(b.get("totale_competenze")), _f(b.get("totale_ritenute"))
    aa, ap = _f(b.get("arr_attuale")), _f(b.get("arr_precedente"))
    netto = _f(b.get("netto_a_pagare"))
    if None in (comp, rit, aa, ap, netto):
        return _check("Checksum mensile", None, "campi totali mancanti")
    calc = comp - rit + aa - ap
    d = abs(calc - netto)
    return _check(
        "Checksum mensile", d <= TOL_CHECKSUM,
        f"{comp:.2f}−{rit:.2f}+{aa:.2f}−{ap:.2f}={calc:.2f} vs netto {netto:.2f} (Δ{d:.2f})",
    )


def _inps(vmap: dict) -> dict:
    v = vmap.get("150")
    if not v:
        return _check("INPS FPLD (150)", None, "voce 150 assente")
    base, rate, rit = _f(v.get("dato_base")), _f(v.get("ore_gg_num_perc")), _f(v.get("ritenute"))
    if None in (base, rate, rit):
        return _check("INPS FPLD (150)", None, "dati voce 150 incompleti")
    exp = base * rate / 100
    d = abs(exp - rit)
    return _check(
        "INPS FPLD (150)", d <= TOL_INPS,
        f"{base:.2f}×{rate:.3f}%={exp:.2f} vs ritenuta {rit:.2f} (Δ{d:.2f})",
    )


def _irpef(vmap: dict) -> dict:
    if "V01" not in vmap or "I01" not in vmap:
        return _check("Catena IRPEF", None, "V01 o I01 assente")
    left = (
        _field(vmap, "V01")
        - _field(vmap, "900")
        + _field(vmap, "891", "dato_figurativo")
        + _field(vmap, "044", "ritenute")
        + _field(vmap, "242", "ritenute")
        - _field(vmap, "I03")
    )
    right = _field(vmap, "I01") + _field(vmap, "I02")
    d = abs(left - right)
    return _check(
        "Catena IRPEF", d <= TOL_IRPEF,
        f"base calcolata {left:.2f} vs imponibile {right:.2f} (Δ{d:.2f})",
    )


def _tfr(b: dict, vmap: dict) -> dict:
    v = vmap.get("C27")
    comp = _f(b.get("totale_competenze"))
    if not v or comp is None or _f(v.get("dato_figurativo")) is None:
        return _check("TFR (C27)", None, "C27 assente")
    fig = _f(v["dato_figurativo"])
    exp = comp / 13.5
    d = abs(exp - fig)
    return _check(
        "TFR (C27)", d <= TOL_TFR,
        f"{comp:.2f}/13.5={exp:.2f} vs accantonato {fig:.2f} (Δ{d:.2f})",
    )


def _conguaglio(b: dict, vmap: dict) -> dict:
    if b.get("mese") != 12:
        return _check("Conguaglio dicembre", None, "non è dicembre")
    if "I71" not in vmap:
        return _check("Conguaglio dicembre", None, "I71 assente")
    exp = _field(vmap, "I64") - _field(vmap, "I65") - _field(vmap, "I68")
    act = _field(vmap, "I71", "ritenute")
    d = abs(exp - act)
    return _check(
        "Conguaglio dicembre", d <= TOL_CONGUAGLIO,
        f"I64−I65−I68={exp:.2f} vs I71 ritenuta {act:.2f} (Δ{d:.2f})",
    )


def _figurative(voci: list[dict]) -> dict:
    codes = [
        v["codice_voce"] for v in voci
        if v.get("competenze") is None and v.get("ritenute") is None
        and v.get("dato_figurativo") is not None
    ]
    return _check(
        "Voci figurative (no cassa)", None,
        ", ".join(codes) if codes else "nessuna",
    )


def _addizionali(vmap: dict) -> dict:
    parts = [
        f"{c} rata {vmap[c].get('ore_gg_num_perc')}→{vmap[c].get('ritenute')}"
        for c in ("H06", "H12", "H30", "H38") if c in vmap
    ]
    return _check("Addizionali rate", None, "; ".join(parts) if parts else "nessuna")


def verify(details: dict) -> dict:
    """Run all deterministic checks over a payslip dict (busta + voci).

    `details` is the output of get_payslip_details: master fields plus a
    "voci" list. Returns a compact verdict — safe for small-context models.
    """
    voci = details.get("voci", [])
    # ponytail: last-wins map; codes are unique per payslip for the ones we check.
    vmap = {v["codice_voce"]: v for v in voci}

    checks = [
        _checksum(details),
        _inps(vmap),
        _irpef(vmap),
        _tfr(details, vmap),
        _conguaglio(details, vmap),
        _addizionali(vmap),
        _figurative(voci),
    ]
    counts = {"pass": 0, "fail": 0, "n/a": 0}
    for c in checks:
        counts[c["status"]] += 1

    return {
        "mese": details.get("mese"),
        "anno": details.get("anno"),
        "is_valid": details.get("is_valid"),
        "elementi_retributivi_totale": details.get("elementi_retributivi_totale"),
        "checks": checks,
        "summary": counts,
    }


def _self_check() -> None:
    busta = {
        "mese": 3, "anno": 2025, "is_valid": 1,
        "elementi_retributivi_totale": 2000.0,
        "totale_competenze": 2000.0, "totale_ritenute": 500.0,
        "arr_attuale": 0.0, "arr_precedente": 0.0, "netto_a_pagare": 1500.0,
        "voci": [
            {"codice_voce": "150", "dato_base": 1000.0, "ore_gg_num_perc": 9.19,
             "ritenute": 91.90, "competenze": None, "dato_figurativo": None},
            {"codice_voce": "V01", "dato_base": 1000.0, "ore_gg_num_perc": None,
             "ritenute": None, "competenze": None, "dato_figurativo": None},
            {"codice_voce": "900", "dato_base": 100.0, "ore_gg_num_perc": None,
             "ritenute": None, "competenze": None, "dato_figurativo": None},
            {"codice_voce": "I01", "dato_base": 900.0, "ore_gg_num_perc": None,
             "ritenute": None, "competenze": None, "dato_figurativo": None},
        ],
    }
    res = verify(busta)
    by = {c["check"]: c["status"] for c in res["checks"]}
    assert by["Checksum mensile"] == "pass", by
    assert by["INPS FPLD (150)"] == "pass", by
    assert by["Catena IRPEF"] == "pass", by  # 1000−100=900 == I01 900

    # Break the checksum: netto off by 100 -> fail.
    busta["netto_a_pagare"] = 1400.0
    bad = {c["check"]: c["status"] for c in verify(busta)["checks"]}
    assert bad["Checksum mensile"] == "fail", bad

    # Break INPS rate math -> fail.
    busta["netto_a_pagare"] = 1500.0
    busta["voci"][0]["ritenute"] = 80.0
    bad2 = {c["check"]: c["status"] for c in verify(busta)["checks"]}
    assert bad2["INPS FPLD (150)"] == "fail", bad2

    print("verify self-check OK")


if __name__ == "__main__":
    _self_check()
