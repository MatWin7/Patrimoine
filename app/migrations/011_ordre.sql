-- Version 11 : ordre choisi des comptes et des actifs (D-070), réglé par glisser-déposer
-- dans « Gérer ». Les lignes existantes gardent l'ordre alphabétique qu'elles avaient.
ALTER TABLE account ADD COLUMN position INTEGER NOT NULL DEFAULT 0;
ALTER TABLE asset ADD COLUMN position INTEGER NOT NULL DEFAULT 0;
-- Un seul tri par table (D-184) : compter les lignes précédentes de chaque ligne prendrait des
-- heures sur une très grande table.
UPDATE account SET position = r.rank
    FROM (SELECT id, ROW_NUMBER() OVER (ORDER BY name, id) AS rank FROM account) r
    WHERE r.id = account.id;
UPDATE asset SET position = r.rank
    FROM (SELECT id, ROW_NUMBER() OVER (ORDER BY name, id) AS rank FROM asset) r
    WHERE r.id = asset.id;

PRAGMA user_version = 11;
