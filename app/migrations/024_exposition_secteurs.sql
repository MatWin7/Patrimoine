-- Version 24 (D-159) : exposition par secteur d'un actif, une ligne par secteur (part en %).
-- Nouvelle table seulement : aucune donnée existante n'est modifiée.

CREATE TABLE IF NOT EXISTS asset_sector (
    asset_id INTEGER NOT NULL REFERENCES asset(id) ON DELETE CASCADE,
    sector   TEXT    NOT NULL CHECK (length(sector) BETWEEN 1 AND 30),
    weight   TEXT    NOT NULL,
    PRIMARY KEY (asset_id, sector)
);

PRAGMA user_version = 24;
