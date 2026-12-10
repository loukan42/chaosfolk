"""Multi-browser pass: one journey replayed in Chromium, Firefox and WebKit, step by step.

    chaosfolk browsers p01.json --browsers chromium,firefox,webkit --devices desktop,mobile

Each scenario is replayed in every requested browser and on every requested device, with a screenshot and a
layout measurement at the start and after each step. The first available browser of the list is the reference:
whatever differs from it (verdict, a step that no longer passes, a JavaScript error, a page that overflows) is a
gap to look at, not yet a defect. Result: <folder>/browsers/browsers.json, which `report` displays.

Exit codes: 0 no gap and everything holds; 1 at least one gap; 2 no complete verdict (a browser is missing, or
the journey does not hold or cannot be replayed in the reference).
"""
import argparse
import asyncio
import re
import sys
from datetime import datetime
from pathlib import Path

NOM_FICHIER = "browsers.json"
DOSSIER = "browsers"
PAR_DEFAUT = "chromium,firefox,webkit"

# Verdict codes written to browsers.json; the report translates them.
HOLDS, BREAKS, FLAKY, RERUN, NO_REPLAY, ABSENT = "holds", "breaks", "flaky", "rerun", "no-replay", "absent"


def liste(texte, permis, quoi, normaliser):
    """Comma-separated option values, reduced to their canonical name, without duplicates."""
    valeurs = []
    for brut in (texte or "").split(","):
        if not brut.strip():
            continue
        valeur = normaliser(brut.strip())
        if valeur not in permis:
            raise ValueError(f"unknown {quoi}: {brut.strip()} (allowed: {', '.join(permis)})")
        valeurs.append(valeur)
    return list(dict.fromkeys(valeurs))


def nom_de_dossier(texte):
    """A portable file name, which the report accepts as an image path."""
    return re.sub(r"[^A-Za-z0-9_.-]", "-", texte).strip(".-") or "journey"


def relatif(chemin, base):
    if not chemin:
        return None
    try:
        return Path(chemin).resolve().relative_to(Path(base).resolve()).as_posix()
    except ValueError:
        return None


def description(etape):
    """A step in a few words: the action and its target or value."""
    args = etape.get("args") or {}
    cible = (etape.get("cible") or {}).get("nom")
    quoi = cible or next((str(args[c]) for c in ("texte", "url", "touche", "option", "sens")
                          if args.get(c) not in (None, "")), "")
    if cible and args.get("texte"):
        quoi += f' = {args["texte"]}'
    return f"{etape.get('action', '?')} {quoi[:80]}".strip()


def verdict(essais, demandes):
    """holds, breaks, flaky, rerun (missing trials) or no-replay."""
    valides = [e for e in essais if e.get("ok") is not None]
    if not valides:
        return NO_REPLAY
    if len(valides) < demandes:
        return RERUN
    casses = sum(1 for e in valides if not e["ok"])
    return HOLDS if casses == 0 else BREAKS if casses == len(valides) else FLAKY


def cellule(essais, demandes, base):
    """Summary of one browser for one scenario and device. Steps and screenshots come from the first trial."""
    premier = essais[0] if essais else {}
    etapes = []
    for e in premier.get("etapes") or []:
        mise = e.get("mise_en_page") or {}
        etapes.append({"etape": e.get("etape"), "action": e.get("action"), "ok": e.get("ok"),
                       "message": e.get("message") or "", "capture": relatif(e.get("capture"), base),
                       "debordement": bool(mise.get("debordement")), "hors_cadre": mise.get("elements") or []})
    raisons = [r for e in essais for r in (e.get("raisons") or [])]
    impossible = next((e.get("rejeu_impossible") for e in essais
                       if e.get("ok") is None and e.get("rejeu_impossible")), None)
    return {"verdict": verdict(essais, demandes), "demandes": demandes,
            "valides": sum(1 for e in essais if e.get("ok") is not None),
            "casses": sum(1 for e in essais if e.get("ok") is False),
            "raisons": list(dict.fromkeys(raisons))[:5], "rejeu_impossible": impossible,
            # step where each trial left the journey: the same one every time proves an impossible gesture here
            "divergences": [(e.get("divergence") or {}).get("etape") for e in essais],
            "erreurs_page": list(dict.fromkeys(x for e in essais for x in (e.get("erreurs_page") or [])))[:5],
            "capture_depart": relatif((premier.get("depart") or {}).get("capture"), base),
            "capture_finale": relatif(premier.get("capture"), base), "etapes": etapes}


def ecarts(cellules, reference):
    """What differs from the reference, browser by browser: verdict, JavaScript error, overflow."""
    ref = cellules.get(reference)
    if not ref or ref.get("verdict") == ABSENT:
        return []
    ref_etapes = {e["etape"]: e for e in ref["etapes"]}
    trouves = []
    for moteur, c in cellules.items():
        if moteur == reference or c.get("verdict") == ABSENT:
            continue
        if c["verdict"] != ref["verdict"]:
            ratee = next((e for e in c["etapes"] if not e["ok"] and ref_etapes.get(e["etape"], {}).get("ok", True)), None)
            detail = f"{reference}: {ref['verdict']}; {moteur}: {c['verdict']}"
            raison = c.get("rejeu_impossible") or "; ".join(c.get("raisons") or [])
            if raison:
                detail += f"; {raison}"
            elif ratee:
                detail += f"; step {ratee['etape']} ({ratee['action']}): {ratee['message']}"
            trouves.append({"navigateur": moteur, "genre": "verdict", "etape": ratee["etape"] if ratee else None,
                            "detail": detail[:400]})
        nouvelles = [x for x in c["erreurs_page"] if x not in ref["erreurs_page"]]
        if nouvelles:
            trouves.append({"navigateur": moteur, "genre": "javascript-error", "etape": None,
                            "detail": f"only in {moteur}: {nouvelles[0][:200]}"})
        for e in c["etapes"]:
            r = ref_etapes.get(e["etape"])
            if e["debordement"] and r is not None and not r["debordement"]:
                elements = f" ({', '.join(e['hors_cadre'][:3])})" if e["hors_cadre"] else ""
                trouves.append({"navigateur": moteur, "genre": "layout", "etape": e["etape"],
                                "detail": f"the page overflows the window after step {e['etape']}{elements}, "
                                          f"not in {reference}"})
                break
    return trouves


async def essai(engine, navigateur, sc, dossier, nom, dossier_horde, captures):
    """A time-bounded replay; an application that does not answer gives a trial without a verdict."""
    limite = max(engine.ESSAI_MAX, 15 * len(sc["etapes"]) + 60)
    try:
        return await asyncio.wait_for(engine.rejouer_un(navigateur, sc, True, dossier, nom, dossier_horde,
                                                        captures_etapes=captures), timeout=limite)
    except asyncio.TimeoutError:
        return {"ok": None, "raisons": [], "rejeu_impossible": f"trial stopped after {limite} s"}
    except Exception as erreur:
        return {"ok": None, "raisons": [], "rejeu_impossible": engine.traduire_erreur(erreur)}


def afficher(ligne, moteurs):
    morceaux = []
    for moteur in moteurs:
        c = ligne["cellules"][moteur]
        texte = c["verdict"] if c["verdict"] == HOLDS else c["verdict"].upper()
        ratee = next((e for e in c.get("etapes") or [] if not e["ok"]), None)
        if ratee and c["verdict"] != HOLDS:
            texte += f" (step {ratee['etape']})"
        morceaux.append(f"{moteur} {texte}")
    print(f"{ligne['nom']}, {ligne['appareil']}: " + " · ".join(morceaux))
    for ecart in ligne["ecarts"]:
        print(f"  gap {ecart['navigateur']} ({ecart['genre']}): {ecart['detail']}")


async def passe(opts):
    from playwright.async_api import async_playwright
    from . import engine
    engine.charger_moteur()
    moteurs = liste(opts.browsers, engine.MOTEURS, "browser",
                    lambda x: engine.alias(x.lower(), engine.ALIAS_NAVIGATEURS))
    if not moteurs:
        raise ValueError("--browsers needs at least one browser")
    appareils = liste(opts.devices, tuple(engine.APPAREILS), "device",
                      lambda x: engine.alias(x.lower(), engine.ALIAS_APPAREILS))
    charges = [engine.charger_scenario(chemin) for chemin in opts.scenarios]
    noms = [nom_de_dossier(fichier.stem) for fichier, _, _ in charges]
    if len(set(noms)) != len(noms):
        raise ValueError("two scenarios have the same file name: rename them before the pass")
    sortie = Path(opts.output).resolve() if opts.output else (Path(charges[0][2]) / DOSSIER).resolve()
    sortie.mkdir(parents=True, exist_ok=True)
    resultat = {"schema": 1, "date": datetime.now().isoformat(timespec="seconds"), "fois": opts.times,
                "reference": None, "navigateurs": {}, "lignes": []}
    async with async_playwright() as pw:
        ouverts = {}
        for moteur in moteurs:
            try:
                ouverts[moteur], _ = await engine.lancer_navigateur(pw, opts.visible, moteur)
                resultat["navigateurs"][moteur] = {"disponible": True, "version": ouverts[moteur].version}
            except RuntimeError as erreur:
                resultat["navigateurs"][moteur] = {"disponible": False, "erreur": engine.premiere_ligne(erreur)}
                print(f"{moteur}: missing, not tested ({engine.premiere_ligne(erreur, 160)})")
        resultat["reference"] = reference = next((m for m in moteurs if m in ouverts), None)
        if reference is None:
            print("None of the requested browsers starts: nothing was replayed. Install with chaosfolk install-browser "
                  + " ".join(moteurs))
            engine.ecrire_json(sortie / NOM_FICHIER, resultat)
            return 2
        print("Browsers: " + ", ".join(f"{m} {v['version']}" for m, v in resultat["navigateurs"].items()
                                       if v["disponible"]) + f"; reference {reference}")
        try:
            for (fichier, sc, dossier_horde), nom in zip(charges, noms):
                propre = engine.alias(sc.get("appareil") or "desktop", engine.ALIAS_APPAREILS)
                for appareil in appareils or [propre]:
                    ligne = {"scenario": fichier.resolve().as_posix(), "nom": nom, "appareil": appareil,
                             "etapes": [description(e) for e in sc["etapes"]], "cellules": {}}
                    for moteur in moteurs:
                        if moteur not in ouverts:
                            ligne["cellules"][moteur] = {"verdict": ABSENT, "etapes": [],
                                                         "erreurs_page": [], "raisons": []}
                            continue
                        dossier = sortie / nom / f"{appareil}-{moteur}"
                        dossier.mkdir(parents=True, exist_ok=True)
                        essais = [await essai(engine, ouverts[moteur], dict(sc, appareil=appareil), dossier,
                                              f"essai{i}", dossier_horde, i == 1) for i in range(1, opts.times + 1)]
                        ligne["cellules"][moteur] = cellule(essais, opts.times, sortie)
                    ligne["ecarts"] = ecarts(ligne["cellules"], reference)
                    resultat["lignes"].append(ligne)
                    afficher(ligne, moteurs)
        finally:
            for navigateur in ouverts.values():
                try:
                    await navigateur.close()
                except Exception:
                    pass
    cible = sortie / NOM_FICHIER
    engine.ecrire_json(cible, resultat)
    total = sum(len(ligne["ecarts"]) for ligne in resultat["lignes"])
    incomplet = (len(ouverts) < len(moteurs)
                 or any(ligne["cellules"][reference]["verdict"] != HOLDS for ligne in resultat["lignes"]))
    print(f"Multi-browser pass: {total} gap(s): file {cible.as_posix()}")
    if incomplet:
        print("Incomplete verdict: a browser is missing, or the journey does not hold in the reference.")
    return 1 if total else 2 if incomplet else 0


def entier(valeur):
    nombre = int(valeur)
    if not 1 <= nombre <= 10:
        raise argparse.ArgumentTypeError("an integer from 1 to 10 is expected")
    return nombre


def main(argv=None):
    parseur = argparse.ArgumentParser(prog="chaosfolk browsers", description=__doc__,
                                      formatter_class=argparse.RawDescriptionHelpFormatter)
    parseur.add_argument("scenarios", nargs="+", help="scenarios written by extract, replayed one after the other")
    parseur.add_argument("--browsers", default=PAR_DEFAUT,
                         help="comma-separated browsers, the first is the reference (default: %(default)s)")
    parseur.add_argument("--devices", help="comma-separated devices: desktop, laptop, tablet, mobile "
                                           "(default: the one of each scenario)")
    parseur.add_argument("--times", type=entier, default=1,
                         help="trials per browser: 1 for coverage, 3 to prove a gap (default: 1)")
    parseur.add_argument("--output", help="results folder (default: browsers/ in the session folder)")
    parseur.add_argument("--visible", action="store_true")
    opts = parseur.parse_args(argv)
    try:
        return asyncio.run(passe(opts))
    except SystemExit as arret:
        # charger_scenario stops with a clear message on an unreadable scenario
        if isinstance(arret.code, str):
            print(f"chaosfolk browsers: {arret.code}", file=sys.stderr)
            return 2
        raise
