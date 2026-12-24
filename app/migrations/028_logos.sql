-- Version 28 (D-173) : logo de chaque actif, dans la base du profil.
-- Nouvelle table seulement : aucune donnée existante n'est modifiée.

-- Logo d'un actif (D-173) : dans la base, donc chiffré avec elle (un dossier d'images dirait en
-- clair quels titres sont suivis). `source` : coingecko, image (déposée par l'utilisateur) ou
-- aucun (initiales : logo retiré, ou introuvable chez CoinGecko). `data` : image en base64.
CREATE TABLE IF NOT EXISTS asset_logo (
    asset_id    INTEGER PRIMARY KEY REFERENCES asset(id) ON DELETE CASCADE,
    source      TEXT NOT NULL CHECK (source IN ('coingecko', 'image', 'aucun')),
    data        TEXT CHECK (data IS NULL OR length(data) <= 140000),
    CHECK ((source = 'aucun') = (data IS NULL))
);

PRAGMA user_version = 28;
