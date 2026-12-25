"""Opérations impossibles refusées (D-189). Données FICTIVES, aucun réseau."""

import ast
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import coherence, db, demo, repository
from app.main import app

AUJOURDHUI = date.today()
HIER = AUJOURDHUI - timedelta(days=1)
ACTIFS = {
    "etf": {"ticker": "ETF.PA"},
    "action": {"ticker": "ACT.PA", "isin": "FR0000000001"},
    "crypto": {"coingecko_id": "bitcoin"},
    "fonds_euros": {},
    "immobilier": {},
    "obligation": {},
}


@pytest.fixture
def api(db_file):
    with TestClient(app) as client:
        yield Api(client)


class Api:
    def __init__(self, client):
        self.client, self.assets = client, {}

    def send(self, method, path, body=None, status=None):
        res = self.client.request(method, path, json=body)
        if status is not None:
            assert res.status_code == status, res.text
        return res.json() if res.content else None

    def compte(self, kind, name=None, **champs):
        body = {"name": name or f"{kind} fictif", "kind": kind, **champs}
        return self.send("POST", "/api/accounts", body, 201)["id"]

    def actif(self, cls):
        if cls not in self.assets:
            body = {"name": f"{cls} fictif", "asset_class": cls, **ACTIFS[cls]}
            self.assets[cls] = self.send("POST", "/api/assets", body, 201)["id"]
        return self.assets[cls]

    def titres(self, compte, cls, status, op_type="achat", jour=HIER, **champs):
        body = {"account_id": compte, "asset_id": self.actif(cls), "op_type": op_type}
        body |= {"op_date": jour.isoformat(), "quantity": "1", "unit_price": "100", **champs}
        return self.send("POST", "/api/operations", body, status)

    def argent(self, compte, op_type, amount, status, jour=HIER, **champs):
        body = {"account_id": compte, "op_type": op_type, "op_date": jour.isoformat()}
        return self.send("POST", "/api/operations", body | {"amount": amount, **champs}, status)

    def operations(self):
        return self.send("GET", "/api/operations")

    def anomalies(self):
        points = self.send("GET", "/api/sante", status=200)["points"]
        return [p for p in points if p["check"] == "impossible"]


def force(compte, actif, op_type="achat", jour=HIER):
    """Opération écrite sans contrôle, comme avant D-189."""
    with db.connection() as conn:
        repository.create_operation(
            conn, compte, actif, jour, op_type, D(1), D(100), None, D(0), "EUR", None
        )


# --- Ce qu'un compte peut contenir -----------------------------------------------------------


def test_etf_sur_un_livret_refuse(api):
    """Le cas signalé par l'utilisateur, avec un message qui dit quoi faire."""
    livret = api.compte("livret", "Livret A fictif", cash="1000")
    for op_type in ("achat", "solde_initial"):
        detail = api.titres(livret, "etf", 422, op_type)["detail"]
        assert "un livret ne contient que de l'argent" in detail
        assert "Choisis un PEA ou un compte-titres" in detail
    assert api.operations() == []


@pytest.mark.parametrize(
    ("kind", "cls", "status"),
    [
        ("pea", "etf", 201),
        ("pea", "obligation", 201),  # convertible d'un PEA-PME : possible, donc admise
        ("pea", "crypto", 422),
        ("pea", "fonds_euros", 422),
        ("cto", "action", 201),
        ("cto", "crypto", 422),
        ("cto", "immobilier", 422),
        ("crypto", "crypto", 201),
        ("crypto", "etf", 422),
        ("assurance_vie", "etf", 201),
        ("assurance_vie", "fonds_euros", 201),
        ("assurance_vie", "crypto", 422),
        ("per", "crypto", 422),
        ("immobilier", "immobilier", 201),
        ("immobilier", "etf", 422),
        ("autre", "crypto", 201),
        ("autre", "fonds_euros", 201),
    ],
)
def test_classes_admises(api, kind, cls, status):
    champs = {} if ACTIFS[cls] else {"quantity": None, "unit_price": None, "amount": "100"}
    api.titres(api.compte(kind), cls, status, **champs)
    assert len(api.operations()) == (status == 201)


def test_table_complete():
    """Chaque type de compte et chaque classe d'actif du schéma ont leur règle et leurs noms."""
    kinds = {"pea", "cto", "crypto", "assurance_vie", "per", "livret", "immobilier", "autre"}
    assert set(coherence.ACCEPTS) == set(coherence.KIND_NAMES) == kinds
    classes = set(coherence.CLASSES)
    assert set(coherence.CLASS_NAMES) == set(coherence.HOMES) == classes
    assert set().union(*coherence.ACCEPTS.values()) == classes


def test_api_dit_ce_que_le_compte_admet(api):
    api.compte("livret")
    api.compte("crypto")
    accepts = {a["kind"]: a["accepts"] for a in api.send("GET", "/api/accounts")}
    assert accepts == {"livret": [], "crypto": ["crypto", "or", "autre"]}


# --- Modifications, transferts, déplacements -------------------------------------------------


def test_modifier_ne_contourne_pas_la_regle(api):
    pea, livret = api.compte("pea"), api.compte("livret")
    op = api.titres(pea, "etf", 201)
    body = {k: op[k] for k in ("asset_id", "op_date", "op_type", "quantity", "unit_price")}
    api.send("PATCH", f"/api/operations/{op['id']}", {**body, "account_id": livret}, 422)
    # Type du compte et classe de l'actif : même refus, rien n'est changé.
    api.send("PATCH", f"/api/accounts/{pea}", {"name": "X", "kind": "livret"}, 422)
    crypto = {"name": "X", "asset_class": "crypto", "coingecko_id": "bitcoin"}
    api.send("PATCH", f"/api/assets/{api.actif('etf')}", crypto, 422)
    assert [a["kind"] for a in api.send("GET", "/api/accounts") if a["id"] == pea] == ["pea"]
    assert api.send("GET", "/api/assets")[0]["asset_class"] == "etf"


def test_deplacement_vers_un_compte_impossible(api):
    pea, livret, cto = api.compte("pea"), api.compte("livret"), api.compte("cto")
    api.titres(pea, "etf", 201)
    detail = api.send("DELETE", f"/api/accounts/{pea}?operations=deplacer&vers={livret}", None, 422)
    assert detail["detail"].startswith("Déplacement refusé")
    api.send("DELETE", f"/api/accounts/{pea}?operations=deplacer&vers={cto}", None, 204)


def test_transferts_de_titres(api):
    pea, cto, livret = api.compte("pea"), api.compte("cto"), api.compte("livret")
    autre_pea = api.compte("pea", "PEA d'une autre banque")
    api.titres(cto, "etf", 201)
    api.titres(pea, "etf", 201)
    api.titres(cto, "etf", 422, "transfert_sortant", to_account_id=livret)
    # Un PEA ne reçoit que de l'argent, ou les titres d'un autre PEA.
    detail = api.titres(cto, "etf", 422, "transfert_sortant", to_account_id=pea)["detail"]
    assert "un PEA ne reçoit que de l'argent" in detail
    api.titres(pea, "etf", 201, "transfert_sortant", to_account_id=autre_pea)
    api.titres(autre_pea, "etf", 201, "transfert_sortant", to_account_id=cto)


# --- Argent ----------------------------------------------------------------------------------


def test_livret_jamais_sous_zero(api):
    livret = api.compte("livret", cash="500")
    detail = api.argent(livret, "retrait", "500.01", 422, AUJOURDHUI)["detail"]
    assert "passe sous zéro (-0.01 EUR)" in detail
    versement = api.argent(livret, "versement", "100", 201, AUJOURDHUI)
    api.argent(livret, "retrait", "600", 201, AUJOURDHUI)
    # Supprimer le versement rendrait le retrait impossible.
    detail = api.send("DELETE", f"/api/operations/{versement['id']}", None, 422)["detail"]
    assert detail.startswith("Suppression refusée")


def test_livret_deja_sous_zero_ne_s_aggrave_pas(api):
    livret = api.compte("livret", cash="10")
    with db.connection() as conn:
        repository.create_operation(
            conn, livret, None, AUJOURDHUI, "retrait", None, None, D(50), D(0), "EUR", None
        )
    api.argent(livret, "retrait", "1", 422, AUJOURDHUI)
    api.argent(livret, "versement", "5", 201)  # va dans le bon sens, même sans suffire
    assert [p["subject"] for p in api.anomalies()] == ["livret fictif"]


def test_retrait_date_d_avant_le_solde_du_livret(api):
    """Le solde saisi aujourd'hui comprenait peut-être déjà ce vieux retrait : pas de refus, ni
    pour lui, ni ensuite pour un vrai retrait. Santé des données dit de vérifier le solde."""
    livret = api.compte("livret", cash="500")
    api.argent(livret, "retrait", "2000", 201)
    api.argent(livret, "retrait", "50", 201, AUJOURDHUI)
    assert len(api.anomalies()) == 1
    detail = api.argent(livret, "retrait", "451", 422, AUJOURDHUI)["detail"]
    assert "passe sous zéro" in detail
    # Un vieux versement alimente bien un livret créé à zéro.
    vide = api.compte("livret", "Livret vide fictif")
    api.argent(vide, "versement", "100", 201)
    api.argent(vide, "retrait", "100", 201, AUJOURDHUI)
    api.argent(vide, "retrait", "1", 422, AUJOURDHUI)


def test_pas_d_euros_sur_un_portefeuille_personnel(api):
    ledger = api.compte("crypto", "Ledger fictif", custody="wallet")
    cto = api.compte("cto", cash="100")
    api.argent(ledger, "versement", "50", 422)
    api.argent(cto, "retrait", "50", 422, to_account_id=ledger)
    api.titres(ledger, "crypto", 201)


def test_devise_d_un_virement_entre_comptes(api):
    """Un retrait en euros vers un compte en dollars disparaissait du patrimoine."""
    euros = api.compte("cto", cash="100")
    dollars = api.compte("cto", "CTO en dollars", currency="USD")
    api.argent(euros, "retrait", "50", 422, to_account_id=dollars)
    api.argent(euros, "retrait", "50", 201)
    # Changer la devise d'un compte ferait oublier ses mouvements d'argent.
    body = {"name": "cto fictif", "kind": "cto", "currency": "USD", "cash": "50"}
    api.send("PATCH", f"/api/accounts/{euros}", body, 422)


# --- Dates et dividendes ---------------------------------------------------------------------


def test_avant_l_ouverture_du_compte(api):
    ouvert = HIER - timedelta(days=10)
    pea = api.compte("pea", opened_on=ouvert.isoformat())
    veille = ouvert - timedelta(days=1)
    assert "n'a été ouvert que le" in api.titres(pea, "etf", 422, jour=veille)["detail"]
    api.titres(pea, "etf", 201, jour=ouvert)
    # Titres déjà détenus : achetés ailleurs avant d'arriver ici, la date peut précéder.
    api.titres(pea, "etf", 201, "solde_initial", jour=veille)
    # Reculer l'ouverture après une opération : refusé aussi.
    body = {"name": "pea fictif", "kind": "pea", "opened_on": HIER.isoformat()}
    api.send("PATCH", f"/api/accounts/{pea}", body, 422)
    demain = (date.today() + timedelta(days=1)).isoformat()
    api.send("POST", "/api/accounts", {"name": "Y", "kind": "pea", "opened_on": demain}, 422)


def test_dividende_d_un_titre_jamais_detenu(api):
    pea, cto = api.compte("pea"), api.compte("cto")
    action = {"asset_id": api.actif("action")}
    assert "jamais été détenu" in api.argent(pea, "dividende", "5", 422, **action)["detail"]
    api.titres(pea, "action", 201)
    api.argent(cto, "dividende", "5", 422, **action)
    # Avant l'achat saisi : l'historique peut manquer, l'app n'en sait rien.
    api.argent(pea, "dividende", "5", 201, jour=HIER - timedelta(days=300), **action)


def test_achat_et_dividende_sur_le_mauvais_compte_se_corrigent(api):
    pea, cto = api.compte("pea"), api.compte("cto")
    action = {"asset_id": api.actif("action"), "op_date": HIER.isoformat()}
    achat = api.titres(cto, "action", 201)["id"]
    dividende = api.argent(cto, "dividende", "5", 201, asset_id=action["asset_id"])["id"]
    bon = {**action, "account_id": pea}
    recu = {**bon, "op_type": "dividende", "amount": "5"}
    api.send("PATCH", f"/api/operations/{dividende}", recu, 422)  # pas encore de titre sur le PEA
    achete = {**bon, "op_type": "achat", "quantity": "1", "unit_price": "100"}
    api.send("PATCH", f"/api/operations/{achat}", achete, 200)
    assert len(api.anomalies()) == 1  # le dividende resté sur le CTO, le temps de le corriger
    api.send("PATCH", f"/api/operations/{dividende}", recu, 200)
    assert api.anomalies() == []
    api.send("DELETE", f"/api/operations/{achat}", None, 422)  # le dividende en dépend


def test_compte_qui_a_envoye_des_titres_se_supprime(api):
    ancien, nouveau = api.compte("cto", "Ancien fictif"), api.compte("cto", "Nouveau fictif")
    api.titres(ancien, "action", 201)
    api.titres(ancien, "action", 201, "transfert_sortant", to_account_id=nouveau)
    api.argent(nouveau, "dividende", "5", 201, asset_id=api.actif("action"))
    api.send("DELETE", f"/api/accounts/{ancien}?operations=supprimer", None, 204)
    assert len(api.anomalies()) == 1


# --- Achats programmés, import ---------------------------------------------------------------


def test_achat_programme_impossible(api):
    livret, pea = api.compte("livret"), api.compte("pea")
    body = {"asset_id": api.actif("etf"), "amount": "50", "day": 5}
    body["start_date"] = HIER.isoformat()
    api.send("POST", "/api/recurring", {**body, "account_id": livret}, 422)
    plan = api.send("POST", "/api/recurring", {**body, "account_id": pea}, 201)
    api.send("PATCH", f"/api/recurring/{plan['id']}", {**body, "account_id": livret}, 422)


def csv(*lignes):
    return "\n".join(["Date;Type;Actif;Quantité;Prix;Montant", *lignes])


def test_import_lignes_impossibles_dites_dans_l_apercu(api):
    livret, pea = api.compte("livret"), api.compte("pea")
    api.actif("etf")
    api.actif("action")
    jour = HIER.strftime("%d/%m/%Y")
    texte = csv(
        f"{jour};Achat;ETF.PA;1;100;", f"{jour};Dividende;ETF.PA;;;5", f"{jour};Versement;;;;50"
    )
    rows = api.send("POST", "/api/import/preview", {"account_id": livret, "text": texte})["rows"]
    assert [r["status"] for r in rows] == ["erreur", "erreur", "ok"]
    assert rows[0]["message"].startswith("Un livret ne contient que de l'argent")
    fait = api.send("POST", "/api/import", {"account_id": livret, "text": texte}, 201)
    assert fait["imported"] == 1
    # Dividende dont l'achat est dans le même fichier : accepté ; sans achat nulle part : non.
    texte = csv(
        f"{jour};Dividende;ETF.PA;;;5",
        f"{jour};Achat;ETF.PA;1;100;",
        f"{jour};Dividende;ACT.PA;;;5",
    )
    rows = api.send("POST", "/api/import/preview", {"account_id": pea, "text": texte})["rows"]
    assert [r["status"] for r in rows] == ["ok", "ok", "erreur"]


def test_import_vers_un_compte_impossible_annule_tout(api):
    pea, livret = api.compte("pea"), api.compte("livret")
    api.titres(pea, "etf", 201)
    texte = csv(f"{HIER:%d/%m/%Y};Transfert sortant;ETF.PA;1;100;")
    corps = {"account_id": pea, "text": texte}
    [row] = api.send("POST", "/api/import/preview", corps, 200)["rows"]
    assert (row["status"], row["op_type"]) == ("ok", "transfert_sortant")
    corps["destinations"] = {str(row["line"]): livret}
    [row] = api.send("POST", "/api/import/preview", corps, 200)["rows"]
    assert row["outflow"]["problem"].startswith("Un livret ne contient que de l'argent")
    detail = api.send("POST", "/api/import", corps, 422)["detail"]
    assert detail.startswith("Import annulé") and len(api.operations()) == 1


def test_dividende_d_une_fusion_refusee(api):
    """L'achat d'une fusion peut être écarté : son dividende l'est aussi, dès l'aperçu, sinon tout
    l'import serait refusé."""
    lignes = Path("tests/fixtures/trade_republic_fictif.csv").read_text("utf-8").splitlines()
    fusion = [x for x in lignes if ",MERGER," in x]
    dividende = next(x for x in lignes if ",DIVIDEND," in x).replace("US00TEST0002", "IE00TEST0006")
    texte = "\n".join([lignes[0], *fusion, dividende.replace("2025-02-10", "2025-04-10")])
    api.compte("cto", institution="Trade Republic")
    for n, isin in enumerate(("LU00TEST0005", "IE00TEST0006")):
        body = {"name": f"Fonds {n}", "asset_class": "etf", "ticker": f"F{n}.PA", "isin": isin}
        api.send("POST", "/api/assets", body, 201)
    rows = api.send("POST", "/api/import/preview", {"text": texte}, 200)["rows"]
    assert [r["status"] for r in rows] == ["erreur"] * 3
    assert api.send("POST", "/api/import", {"text": texte}, 201)["imported"] == 0


def test_dividende_propose_seulement_apres_l_ouverture(api):
    cto = api.compte("cto", opened_on=(HIER - timedelta(days=60)).isoformat())
    api.titres(cto, "action", 201, "solde_initial", jour=HIER - timedelta(days=200))
    jours = [HIER - timedelta(days=n) for n in (100, 30)]  # avant et après l'ouverture
    with db.connection() as conn:
        for jour in jours:
            row = (api.actif("action"), jour.isoformat())
            conn.execute("INSERT INTO dividend VALUES (?, ?, '7.5', 'EUR')", row)
    pending = api.send("GET", "/api/dividends")["pending"]
    assert [p["ex_date"] for p in pending] == [jours[1].isoformat()]


# --- Ce qui était déjà enregistré ------------------------------------------------------------


def test_anomalie_existante_signalee_sans_rien_bloquer(api):
    livret, pea = api.compte("livret", "Livret A fictif"), api.compte("pea")
    etf = api.actif("etf")
    for _ in range(3):
        force(livret, etf)
    [point] = api.anomalies()
    assert point["severity"] == "alerte" and "(et 2 autres opérations)" in point["detail"]
    # Le reste de l'app marche, et la ligne ne grossit pas.
    api.titres(pea, "etf", 201)
    api.titres(livret, "etf", 422)
    # Trois sorties possibles : vers le bon compte, corriger l'opération, la supprimer.
    api.titres(livret, "etf", 201, "transfert_sortant", to_account_id=api.compte("autre"))
    ids = [o["id"] for o in api.operations() if o["account_id"] == livret]
    op = {"account_id": pea, "asset_id": etf, "op_type": "achat", "op_date": HIER.isoformat()}
    body = {**op, "quantity": "1", "unit_price": "100"}
    api.send("PATCH", f"/api/operations/{ids[0]}", body, 200)
    api.send("DELETE", f"/api/operations/{ids[1]}", None, 204)


def test_achat_et_vente_sur_un_livret_se_suppriment(api):
    livret = api.compte("livret")
    force(livret, api.actif("etf"))
    force(livret, api.actif("etf"), "vente")
    achat, vente = (o["id"] for o in api.operations())
    api.send("DELETE", f"/api/operations/{vente}", None, 204)
    api.send("DELETE", f"/api/operations/{achat}", None, 204)
    assert api.anomalies() == []


def test_compte_qui_a_alimente_un_livret_se_supprime(api):
    cto, livret = api.compte("cto", cash="50"), api.compte("livret")
    api.argent(cto, "retrait", "50", 201, to_account_id=livret)
    api.argent(livret, "retrait", "50", 201)
    api.send("DELETE", f"/api/accounts/{cto}?operations=supprimer", None, 204)
    assert len(api.anomalies()) == 1  # le livret, désormais à découvert, est signalé


def test_anomalie_ancienne_sans_effet_sur_un_changement_sans_rapport(api):
    pea = api.compte("pea", "PEA fictif", opened_on=HIER.isoformat())
    force(pea, api.actif("etf"), jour=HIER - timedelta(days=9))
    fonds = {"name": "etf fictif", "asset_class": "fonds", "ticker": "ETF.PA"}
    api.send("PATCH", f"/api/assets/{api.actif('etf')}", fonds, 200)
    cto = {"name": "PEA fictif", "kind": "cto", "opened_on": HIER.isoformat()}
    api.send("PATCH", f"/api/accounts/{pea}", cto, 200)


def test_changer_le_type_du_compte_corrige_l_anomalie(api):
    livret = api.compte("livret", "Compte mal typé")
    force(livret, api.actif("etf"))
    # D'un type impossible à un autre : toujours refusé.
    api.send("PATCH", f"/api/accounts/{livret}", {"name": "Z", "kind": "crypto"}, 422)
    api.send("PATCH", f"/api/accounts/{livret}", {"name": "Z", "kind": "cto"}, 200)
    assert api.anomalies() == []


def test_action_hors_eee_sur_un_pea_a_verifier(api):
    """L'ISIN n'est qu'un indice du siège de la société : signalé, jamais refusé."""
    pea = api.compte("pea")
    body = {"name": "Action US fictive", "asset_class": "action", "ticker": "USA"}
    api.assets["us"] = api.send("POST", "/api/assets", body | {"isin": "US0000000001"}, 201)["id"]
    api.titres(pea, "us", 201)
    points = api.send("GET", "/api/sante")["points"]
    assert [p["severity"] for p in points if p["check"] == "pea"] == ["info"]


@pytest.mark.parametrize("grand", [False, True])
def test_demos_sans_anomalie(db_file, grand):
    db.init_db(db_file)
    with db.connection(db_file) as conn:
        (demo.fill_grand if grand else demo.fill_demo)(conn)
        assert coherence.current(conn) == []


# --- Espèces conservées (D-191) --------------------------------------------------------------


def especes(api, compte):
    return D(next(a["cash"] for a in api.send("GET", "/api/accounts") if a["id"] == compte))


def modifier(api, compte, kind, status=200, **champs):
    """Le corps qu'envoie la fenêtre « Modifier » : tout le compte."""
    old = next(a for a in api.send("GET", "/api/accounts") if a["id"] == compte)
    body = {k: old[k] for k in ("name", "currency", "cash", "deposits_before", "opened_on")}
    return api.send("PATCH", f"/api/accounts/{compte}", body | {"kind": kind, **champs}, status)


def deplacer(api, compte, vers, status=204):
    url = f"/api/accounts/{compte}?operations=deplacer&vers={vers}"
    return api.send("DELETE", url, None, status)


@pytest.mark.parametrize("sens", ["ancien vers recent", "recent vers ancien"])
def test_fusion_de_livrets_additionne_les_soldes(api, sens):
    a = api.compte("livret", "Livret A fictif", cash="1000")
    api.argent(a, "versement", "100", 201, AUJOURDHUI)
    b = api.compte("livret", "Livret B fictif", cash="500")
    api.argent(a, "retrait", "50", 201, AUJOURDHUI, to_account_id=b)  # entre les deux : effacé
    depart, arrivee = (a, b) if sens == "ancien vers recent" else (b, a)
    deplacer(api, depart, arrivee)
    assert especes(api, arrivee) == 1600
    api.argent(arrivee, "retrait", "10", 201, AUJOURDHUI)  # et le solde bouge toujours
    assert especes(api, arrivee) == 1590


def test_fusion_garde_la_date_du_solde_le_plus_recent(api):
    """Un dividende plus ancien que ce solde, validé après la fusion, y est déjà compté."""
    a, b = api.compte("cto", "A fictif", cash="10"), api.compte("cto", "B fictif", cash="5")
    with db.connection() as conn:
        conn.execute("UPDATE account SET cash_date = '2026-01-15' WHERE id = ?", (a,))
        conn.execute("UPDATE account SET cash_date = '2026-06-01' WHERE id = ?", (b,))
    deplacer(api, a, b)
    [compte] = api.send("GET", "/api/accounts")
    assert (compte["cash"], compte["cash_date"]) == ("15", "2026-06-01")


def test_fusion_de_livrets_sans_operation_ni_date(api):
    """Solde seul, et livret d'avant la date de saisie du solde."""
    a, b = api.compte("livret", "A fictif", cash="1000"), api.compte("livret", "B fictif")
    with db.connection() as conn:
        conn.execute("UPDATE account SET cash_date = NULL")
    deplacer(api, a, b)
    assert especes(api, b) == 1000


@pytest.mark.parametrize("arrivee", ["cto", "pea", "assurance_vie"])
@pytest.mark.parametrize("depart", ["cto", "pea", "livret"])
def test_fusion_conserve_les_especes(api, depart, arrivee):
    """Soldes saisis ou déduits des versements, avec des versements supposés des deux côtés."""
    a, b = api.compte(depart, "Départ fictif"), api.compte(arrivee, "Arrivée fictive")
    if depart == "livret":
        api.argent(a, "versement", "300", 201)
    else:
        # 100 € payés par un versement supposé, la veille de la vente
        api.titres(a, "etf", 201, jour=HIER - timedelta(days=1))
        api.titres(a, "etf", 201, "vente", unit_price="130")
    api.argent(b, "versement", "40", 201, jour=HIER - timedelta(days=5))
    api.titres(b, "action", 201, jour=HIER - timedelta(days=3))
    api.titres(b, "action", 201, "vente", unit_price="110")
    total = especes(api, a) + especes(api, b)
    assert total > 200
    deplacer(api, a, b)
    assert especes(api, b) == total


def test_fusion_de_pea_garde_les_versements(api):
    a = api.compte("pea", "PEA A fictif", deposits_before="1000")
    b = api.compte("pea", "PEA B fictif", deposits_before="200")
    api.titres(a, "etf", 201)
    deplacer(api, a, b)
    [compte] = api.send("GET", "/api/accounts")
    assert (compte["cash"], compte["deposits"]) == ("1100", "1200")
    assert compte["deposits_before"] == "1200"


def test_fusion_garde_l_annee_des_versements_supposes(api):
    """PER : les versements de l'année sont déductibles, leur date compte."""
    a = api.compte("per", "PER A fictif")
    b = api.compte("per", "PER B fictif", deposits_before="500")
    api.titres(a, "etf", 201)  # 100 € supposés versés ce jour-là
    deplacer(api, a, b)
    [compte] = api.send("GET", "/api/accounts")
    assert (compte["cash"], compte["deposits"], compte["deposits_before"]) == ("500", "600", "500")
    [versement] = [o for o in api.operations() if o["op_type"] == "versement"]
    assert (versement["op_date"], versement["amount"]) == (HIER.isoformat(), "100")


def test_fusion_vers_un_compte_immobilier(api):
    """Il n'a pas de champ où garder un solde : refus, rien n'est perdu."""
    livret, immo = api.compte("livret", cash="1000"), api.compte("immobilier")
    api.argent(livret, "versement", "1", 201)
    assert "immobilier" in deplacer(api, livret, immo, 422)["detail"]
    assert especes(api, livret) == 1001


def test_fusion_refusee_si_le_total_serait_faux(api):
    """Solde remis à zéro après une vente (argent parti sans retrait saisi) : dans un PEA, les
    espèces se déduisent des opérations et cet argent reviendrait."""
    cto, pea = api.compte("cto"), api.compte("pea")
    api.titres(cto, "etf", 201, jour=HIER - timedelta(days=1))
    api.titres(cto, "etf", 201, "vente")
    modifier(api, cto, "cto", cash="0")
    detail = deplacer(api, cto, pea, 422)["detail"]
    assert detail.startswith("Déplacement refusé") and "100.00 EUR" in detail
    # De même en changeant son type : l'argent reviendrait.
    assert "Il manque sans doute un retrait" in modifier(api, cto, "pea", 422)["detail"]
    assert especes(api, pea) == 0 and len(api.send("GET", "/api/accounts")) == 2


@pytest.mark.parametrize("kind", ["pea", "assurance_vie", "per"])
def test_livret_change_en_compte_a_versements(api, kind):
    livret = api.compte("livret", cash="1000")
    api.argent(livret, "retrait", "200", 201, AUJOURDHUI)
    detail = modifier(api, livret, kind, 422, cash="0", deposits_before="0")["detail"]
    assert "de 800.00 à 0.00 EUR" in detail and "ou 1000.00 EUR" in detail
    assert especes(api, livret) == 800
    modifier(api, livret, kind, cash="0", deposits_before="1000")
    assert especes(api, livret) == 800


def test_changement_de_type_avec_un_total_verse_indique(api):
    """Total versé lu à la banque : c'est lui qui compte, même s'il donne moins d'espèces."""
    cto = api.compte("cto", cash="1000")
    modifier(api, cto, "pea", cash="0", deposits_before="700")
    assert especes(api, cto) == 700


def test_compte_avec_des_especes_change_en_immobilier(api):
    cto = api.compte("cto", cash="1000")
    assert "retrait" in modifier(api, cto, "immobilier", 422, cash="0")["detail"]
    api.argent(cto, "retrait", "1000", 201, AUJOURDHUI)
    modifier(api, cto, "immobilier", cash="0")


def test_changer_la_devise_garde_le_solde_affiche(api):
    cto = api.compte("cto", cash="1000")
    api.titres(cto, "etf", 201)
    api.titres(cto, "etf", 201, "vente", unit_price="600")
    assert especes(api, cto) == 1500
    modifier(api, cto, "cto", currency="USD")
    assert especes(api, cto) == 1500
    pea = api.compte("pea", deposits_before="1000")
    api.titres(pea, "etf", 201)
    api.titres(pea, "etf", 201, "vente", unit_price="600")
    assert "opérations en EUR" in modifier(api, pea, "pea", 422, currency="USD")["detail"]
    vide = api.compte("pea", "PEA vide fictif", deposits_before="1000")
    modifier(api, vide, "pea", currency="USD")
    assert especes(api, vide) == 1000


def test_livret_devenu_pea_puis_compte_titres(api):
    """Le vieux solde du livret ne revient pas."""
    compte = api.compte("livret", cash="1000")
    modifier(api, compte, "pea", cash="0", deposits_before="1000")
    api.argent(compte, "retrait", "400", 201, AUJOURDHUI)
    modifier(api, compte, "cto")
    assert especes(api, compte) == 600


def test_retirer_le_produit_d_une_vente_d_un_portefeuille(api):
    ledger = api.compte("crypto", "Ledger fictif", custody="wallet")
    banque = api.compte("livret")
    api.titres(ledger, "crypto", 201, jour=HIER - timedelta(days=2))
    api.argent(ledger, "retrait", "50", 422, to_account_id=banque)  # rien n'a été vendu
    api.titres(ledger, "crypto", 201, "vente", unit_price="150")
    api.argent(ledger, "retrait", "150", 422, HIER - timedelta(days=1))  # avant la vente
    api.argent(ledger, "retrait", "151", 422, to_account_id=banque)  # plus que la vente
    api.argent(ledger, "retrait", "150", 201, to_account_id=banque)
    assert (especes(api, ledger), especes(api, banque)) == (0, 150)
    api.argent(ledger, "versement", "10", 422)
    assert api.anomalies() == []
    # L'actif peut partir avec ses opérations ; le retrait qui reste est signalé.
    api.send("DELETE", f"/api/assets/{api.actif('crypto')}?operations=supprimer", None, 204)
    assert len(api.anomalies()) == 1


# --- Aucune route oubliée --------------------------------------------------------------------

ECRITURES = {
    "create_operation", "update_operation", "delete_operation", "save_operation",
    "remove_with_operations", "update_account", "update_asset", "save_recurring",
}  # fmt: skip
# Appelées par une route qui a déjà ouvert le contrôle.
SOUS_CONTROLE = {
    ("operations.py", "save_operation"),
    ("operations.py", "save_holding"),
    ("imports.py", "_import_plans"),
}


def test_toute_ecriture_de_l_api_passe_par_le_controle():
    oublis = []
    for fichier in sorted(Path("app/api").glob("*.py")):
        for fonction in ast.parse(fichier.read_text(encoding="utf-8")).body:
            if not isinstance(fonction, ast.FunctionDef):
                continue
            noms = {
                n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
                for n in ast.walk(fonction)
                if isinstance(n, ast.Call)
            }
            if noms & ECRITURES and "guard" not in noms:
                if (fichier.name, fonction.name) not in SOUS_CONTROLE:
                    oublis.append(f"{fichier.name} : {fonction.name}")
    assert oublis == []
