-- Version 26 (D-171) : dividendes publiés, proposés à valider.
-- Nouvelles tables seulement : aucune donnée existante n'est modifiée.

-- Dividendes publiés par Yahoo (D-171), par action, ajustés des divisions comme les clôtures :
-- proposés avec la quantité détenue la veille du détachement, jamais enregistrés seuls.
CREATE TABLE IF NOT EXISTS dividend (
    asset_id    INTEGER NOT NULL REFERENCES asset(id) ON DELETE CASCADE,
    ex_date     TEXT    NOT NULL,           -- jour de détachement (YYYY-MM-DD)
    amount      TEXT    NOT NULL,           -- Decimal > 0, montant brut par action
    currency    TEXT    NOT NULL CHECK (length(currency) = 3),
    PRIMARY KEY (asset_id, ex_date)
);
-- Propositions déjà traitées, par compte : validée (operation_id ; l'opération supprimée, la
-- proposition revient) ou ignorée (operation_id NULL).
CREATE TABLE IF NOT EXISTS dividend_done (
    asset_id     INTEGER NOT NULL REFERENCES asset(id)   ON DELETE CASCADE,
    account_id   INTEGER NOT NULL REFERENCES account(id) ON DELETE CASCADE,
    ex_date      TEXT    NOT NULL,
    operation_id INTEGER REFERENCES operation(id) ON DELETE CASCADE,
    PRIMARY KEY (asset_id, account_id, ex_date)
);
-- Depuis quel jour les dividendes d'un actif ont été demandés à Yahoo.
CREATE TABLE IF NOT EXISTS dividend_check (
    asset_id    INTEGER PRIMARY KEY REFERENCES asset(id) ON DELETE CASCADE,
    since       TEXT    NOT NULL
);

PRAGMA user_version = 26;
