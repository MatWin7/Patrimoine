-- Version 23 (D-156) : exposition géographique d'un actif, une ligne par pays (part en %).
-- Nouvelle table seulement : aucune donnée existante n'est modifiée.

CREATE TABLE IF NOT EXISTS asset_country (
    asset_id INTEGER NOT NULL REFERENCES asset(id) ON DELETE CASCADE,
    country  TEXT    NOT NULL CHECK (length(country) = 2 AND country = upper(country)),
    weight   TEXT    NOT NULL,
    PRIMARY KEY (asset_id, country)
);

PRAGMA user_version = 23;
