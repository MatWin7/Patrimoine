-- Version 25 (D-163) : divisions et regroupements d'actions, une ligne par actif et par date.
-- Nouvelle table seulement : aucune donnée existante n'est modifiée.

CREATE TABLE IF NOT EXISTS split (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id    INTEGER NOT NULL REFERENCES asset(id) ON DELETE CASCADE,
    split_date  TEXT    NOT NULL,           -- YYYY-MM-DD
    to_shares   TEXT    NOT NULL,           -- Decimal > 0
    from_shares TEXT    NOT NULL,           -- Decimal > 0
    status      TEXT    NOT NULL CHECK (status IN ('appliquee', 'proposee', 'ignoree')),
    source      TEXT    NOT NULL DEFAULT 'manuel' CHECK (source IN ('manuel', 'yahoo')),
    UNIQUE (asset_id, split_date)
);

PRAGMA user_version = 25;
