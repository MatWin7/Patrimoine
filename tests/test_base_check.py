"""Contenu d'une base restaurée contrôlé avant de l'accepter (D-184), et lancement qui survit à un
profil impossible à mettre à jour. Données FICTIVES."""

import re
import sqlite3
import time
from contextlib import closing

import pytest

from app import backup, base_check, db, demo, migrate, profiles

# Colonnes TEXT sans contrôle de valeur : textes libres, codes, horodatages jamais relus.
FREE = {
    "account": {"name", "kind", "institution", "currency", "created_at", "custody"},
    "asset": {"name", "asset_class", "isin", "ticker", "coingecko_id", "currency", "category"},
    "operation": {
        "op_type", "currency", "note", "source", "import_key", "destination", "reward_kind",
        "created_at",
    },
    "price": {"currency", "source"},
    "fx_rate": {"currency"},
    "price_history": {"currency", "source"},
    "benchmark": {"kind", "label", "grp", "ticker"},
    "recurring": {"frequency", "note"},
    "category_target": {"category"},
    "watchlist": {"name"},
    "watchlist_item": {"label", "ticker"},
    "defi_line": {
        "protocol", "chain_name", "market", "market_name", "token", "symbol", "created_at",
    },
    "defi_rate": {"market", "token", "side"},
    "debt": {"name", "kind", "institution", "currency"},
    "defi_borrow": {"chain_name", "market", "market_name", "token", "symbol"},
    "defi_reserve": {"market", "token"},
    "asset_country": {"country"},
    "asset_sector": {"sector"},
    "asset_logo": {"source", "data"},  # image relue à l'affichage (D-173)
    "split": {"status", "source"},
    "dividend": {"currency"},
    "preference": {"key", "value"},
}  # fmt: skip


def test_toute_colonne_texte_du_schema_est_rangee(tmp_path):
    """Une migration qui ajoute un nombre ou une date doit l'ajouter à app/base_check.py."""
    path = tmp_path / "neuve.db"
    db.init_db(path)
    with db.connection(path) as conn:
        tables = [
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if not r[0].startswith("sqlite_")
        ]
        for table in tables:
            texte = {r[1] for r in conn.execute(f"PRAGMA table_info({table})") if r[2] == "TEXT"}
            controle = [
                set(m.get(table, ()))
                for m in (base_check.NUMBERS, base_check.DATES, base_check.STAMPS)
            ]
            assert set().union(*controle, FREE.get(table, set())) == texte, table


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("PATRIMOINE_DB", raising=False)
    monkeypatch.setattr(profiles, "DATA_DIR", tmp_path)
    profiles.reset_sessions()
    yield tmp_path
    profiles.reset_sessions()


def base_avec(tmp_path, sql: str, *, contraintes: bool = False) -> bytes:
    path = tmp_path / "recue.db"
    path.unlink(missing_ok=True)
    db.init_db(path)
    conn = sqlite3.connect(path)
    if not contraintes:
        conn.execute("PRAGMA foreign_keys = OFF")
    conn.executescript(
        "INSERT INTO account (id, name, kind) VALUES (1, 'PEA fictif', 'pea');"
        "INSERT INTO asset (id, name, asset_class, ticker, currency)"
        " VALUES (1, 'Action fictive', 'action', 'DEMO~X', 'EUR');" + sql
    )
    conn.commit()
    conn.close()
    return path.read_bytes()


OPERATION = (
    "INSERT INTO operation (account_id, asset_id, op_date, op_type, quantity, unit_price, currency)"
    " VALUES (1, {actif}, '{jour}', 'achat', '{qte}', '10', 'EUR');"
)


@pytest.mark.parametrize(
    "sql, message",
    [
        ("UPDATE asset SET ter = '1e999999999'", "nombre impossible"),
        ("UPDATE asset SET ter = '1e-999999999'", "nombre impossible"),
        ("UPDATE account SET cash = 'NaN'", "nombre impossible"),
        ("UPDATE account SET cash = 'beaucoup'", "nombre impossible"),
        (f"UPDATE account SET cash = '{'9' * 5000}'", "nombre impossible"),
        ("UPDATE account SET cash = x'3130'", "valeur impossible"),  # octets, pas du texte
        ("INSERT INTO fx_rate VALUES ('2025-01-02', 'USD', '0')", "nombre impossible"),
        (OPERATION.format(actif=1, jour="2025-01-02", qte="1e40"), "nombre impossible"),
        (OPERATION.format(actif=1, jour="0001-01-01", qte="1"), "date impossible"),
        ("UPDATE account SET id = 9007199254740993", "valeur impossible"),
        (OPERATION.format(actif=1, jour="demain", qte="1"), "date impossible"),
        (OPERATION.format(actif=99, jour="2025-01-02", qte="1"), "absent"),
        (
            "INSERT INTO debt (name, kind, principal, start_date, months)"
            " VALUES ('Prêt fictif', 'autre', '1', '2025-01-01', 9000000000)",
            "durée impossible",
        ),
        ("ALTER TABLE account ADD COLUMN intrus TEXT", "tables"),
        ("DROP TABLE preference", "tables"),
        ("ALTER TABLE account ADD COLUMN x TEXT AS (hex(name))", "calculs"),
    ],
)
def test_contenu_impossible_refuse(data_dir, tmp_path, sql, message):
    with pytest.raises(profiles.ProfileError, match=message) as err:
        profiles.restore("Piège", base_avec(tmp_path, sql))
    assert "999" not in str(err.value) and "beaucoup" not in str(err.value)  # valeur jamais citée
    assert profiles.load() == []
    assert not list(data_dir.glob(".restauration-*"))


def test_valeurs_ordinaires_acceptees(data_dir, tmp_path):
    """Prix calculé à 28 chiffres, jeton minuscule, zéro avec exposant : rien de tout cela n'est
    un piège."""
    sql = (
        OPERATION.format(actif=1, jour="1995-06-30", qte="0.000000012345678901234567890123")
        + OPERATION.format(actif=1, jour="2025-06-30", qte="1E+3")
        + "UPDATE account SET cash = '0E-18', deposits_before = '-12.50';"
        "INSERT INTO price_history VALUES (1, '2025-01-02', '1.234E-9', 'EUR', 'yahoo');"
        "INSERT INTO price VALUES (1, '2025-01-02T10:00:00Z', '3', 'EUR', 'yahoo');"
    )
    profile, _ = profiles.restore("Marie", base_avec(tmp_path, sql, contraintes=True))
    assert profiles.db_file(profile).is_file()


def test_annee_mal_tapee_d_autrefois_acceptee(data_dir, tmp_path):
    """« 0202 » pouvait être enregistré avant D-138 : une ligne fausse, pas une base à refuser."""
    sql = OPERATION.format(actif=1, jour="0202-03-01", qte="1")
    assert profiles.restore("Marie", base_avec(tmp_path, sql, contraintes=True))[0].name == "Marie"


def test_index_qui_calcule_sans_fin_refuse(data_dir, tmp_path):
    """Vérifier l'intégrité recalcule chaque index : celui-ci prendrait 2 Go et des heures."""
    recue = base_avec(
        tmp_path,
        'CREATE INDEX piege ON watchlist (length("hex"(zeroblob(400000000 + position))));',
    )
    debut = time.monotonic()
    with pytest.raises(profiles.ProfileError, match="calculs"):
        profiles.restore("Piège", recue)
    assert time.monotonic() - debut < 10


def test_duree_bornee(tmp_path):
    conn = sqlite3.connect(":memory:")
    db.limit(conn, 0.2)
    sans_fin = (
        "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT max(x) FROM n"
    )
    with pytest.raises(db.Error, match="interrupted"):
        conn.execute(sans_fin).fetchone()
    with pytest.raises(db.Error, match="too big"):
        conn.execute("SELECT length(zeroblob(400000000))").fetchone()
    conn.close()


def _schema_modifie(tmp_path, avant: str, apres: str, sql: str) -> bytes:
    """Base dont le schéma a perdu une contrainte, puis reçu une ligne qui ne la respecte pas."""
    path = tmp_path / "recue.db"
    path.write_bytes(base_avec(tmp_path, ""))
    conn = sqlite3.connect(path)
    conn.executescript(
        "PRAGMA writable_schema = ON;"
        f"UPDATE sqlite_master SET sql = replace(sql, '{avant}', '{apres}');"
        "PRAGMA writable_schema = OFF;"
    )
    conn.close()
    conn = sqlite3.connect(path)
    conn.executescript(sql)
    conn.commit()
    conn.close()
    return path.read_bytes()


def test_contraintes_retirees_du_fichier(data_dir, tmp_path):
    jour = _schema_modifie(
        tmp_path,
        "CHECK (day BETWEEN 1 AND 28)",
        "",
        "INSERT INTO recurring (account_id, asset_id, amount, frequency, day, start_date)"
        " VALUES (1, 1, '10', 'mensuel', 31, '2025-01-01');",
    )
    with pytest.raises(profiles.ProfileError, match="table recurring"):
        profiles.restore("Piège", jour)
    lien = _schema_modifie(
        tmp_path,
        "REFERENCES account(id) ON DELETE RESTRICT",
        "",
        "PRAGMA foreign_keys = OFF;"
        + OPERATION.format(actif=1, jour="2025-01-02", qte="1")
        + "UPDATE operation SET account_id = 99;",
    )
    with pytest.raises(profiles.ProfileError, match="absent"):
        profiles.restore("Piège", lien)


def test_restauration_garde_tout(data_dir, tmp_path):
    """Les lignes passent dans une base neuve : aucune ne manque, les numéros déjà donnés à une
    opération supprimée ne resservent pas, et rien du schéma reçu ne reste."""
    path = tmp_path / "demo.db"
    db.init_db(path)
    with db.connection(path) as conn:
        demo.fill_demo(conn)
        conn.execute("UPDATE sqlite_sequence SET seq = 5000 WHERE name = 'operation'")
        conn.execute("CREATE INDEX en_plus ON operation (op_date)")
    profile, _ = profiles.restore("Copie", path.read_bytes())

    def contenu(fichier):
        with closing(sqlite3.connect(fichier)) as conn:
            tables = sorted(base_check._columns(conn)) + ["sqlite_sequence"]
            return {t: sorted(map(repr, conn.execute(f'SELECT * FROM "{t}"'))) for t in tables}

    copie = profiles.db_file(profile)
    assert contenu(copie) == contenu(path)
    with closing(sqlite3.connect(copie)) as conn:
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'en_plus'").fetchone()


def test_demo_complete_acceptee(data_dir, tmp_path):
    path = tmp_path / "demo.db"
    db.init_db(path)
    with db.connection(path) as conn:
        demo.fill_demo(conn)
    assert profiles.restore("Copie", path.read_bytes())[0].name == "Copie"


def test_ancienne_base_aux_liens_casses_refusee(data_dir, tmp_path):
    path = tmp_path / "recue.db"
    path.write_bytes(base_avec(tmp_path, OPERATION.format(actif=99, jour="2025-01-02", qte="1")))
    conn = sqlite3.connect(path)
    conn.executescript(f"DROP TABLE preference; PRAGMA user_version = {db.SCHEMA_VERSION - 1};")
    conn.close()
    with pytest.raises(profiles.ProfileError, match="mise à jour"):
        profiles.restore("Ancienne", path.read_bytes())


def test_ordre_d_une_tres_grande_base_ancienne(tmp_path):
    """Migration 011 : un tri, pas une comparaison de chaque ligne à toutes les autres."""
    script = (db.MIGRATIONS_DIR / "011_ordre.sql").read_text(encoding="utf-8")
    conn = sqlite3.connect(tmp_path / "grande.db")
    conn.executescript(
        "CREATE TABLE account (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);"
        "CREATE TABLE asset (id INTEGER PRIMARY KEY, name TEXT NOT NULL);"
    )
    conn.executemany("INSERT INTO account (name) VALUES (?)", [("b",), ("a",), ("C",)])
    conn.executemany("INSERT INTO asset (name) VALUES (?)", [("z",), ("a",), ("z",)])
    conn.executemany("INSERT INTO asset (name) VALUES (?)", (("zz",) for _ in range(200_000)))
    debut = time.monotonic()
    conn.executescript(script)
    assert time.monotonic() - debut < 20
    assert [r[0] for r in conn.execute("SELECT position FROM account ORDER BY id")] == [3, 2, 1]
    rangs = [r[0] for r in conn.execute("SELECT position FROM asset ORDER BY id LIMIT 4")]
    assert rangs == [2, 1, 3, 4]
    conn.close()


# --- Lancement -----------------------------------------------------------------------------------


def en_retard(path, *, casse: bool = False):
    db.init_db(path)
    conn = sqlite3.connect(path)
    if casse:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "INSERT INTO target (asset_id, pct) VALUES (99, '10')"  # actif absent
        )
    conn.executescript(f"DROP TABLE preference; PRAGMA user_version = {db.SCHEMA_VERSION - 1};")
    conn.close()
    return path


def test_un_profil_en_panne_n_empeche_pas_les_autres(tmp_path):
    casse, sain = en_retard(tmp_path / "a.db", casse=True), en_retard(tmp_path / "b.db")
    messages = migrate.upgrade([casse, sain], one_by_one=True)
    assert "ratée" in messages[0] and "avant-migration" in messages[0]
    assert migrate.read_version(sain) == db.SCHEMA_VERSION
    assert migrate.read_version(casse) == db.SCHEMA_VERSION - 1  # laissée telle quelle
    assert "reste fermé" in migrate.failures[casse] and str(tmp_path) not in migrate.failures[casse]
    # Relancer ne remplit pas le disque : la copie identique déjà faite sert encore.
    copies = sorted(backup.backup_dir().glob("a-avant-migration-*.db"))
    time.sleep(1.1)  # le nom d'une copie porte l'heure, à la seconde près
    assert copies[0].name in migrate.upgrade([casse, sain], one_by_one=True)[0]
    assert sorted(backup.backup_dir().glob("a-avant-migration-*.db")) == copies


def test_tous_les_profils_en_panne_arretent_le_lancement(tmp_path):
    bases = [en_retard(tmp_path / f"{n}.db", casse=True) for n in "ab"]
    with pytest.raises(migrate.UpgradeError, match=re.escape("b.db")):
        migrate.upgrade(bases, one_by_one=True)
