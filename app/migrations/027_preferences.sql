-- Version 27 (D-183) : réglages de la page et colonnes d'import retenues, dans la base du profil.
-- Nouvelle table seulement : aucune donnée existante n'est modifiée.

-- Réglages de la page (disposition, filtre, projection, repères fiscaux) et colonnes d'import
-- retenues (D-183) : dans la base, donc chiffrés avec elle. `value` : objet JSON.
CREATE TABLE IF NOT EXISTS preference (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL
);

PRAGMA user_version = 27;
