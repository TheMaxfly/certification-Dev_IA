#!/usr/bin/env bash
# Preuve de fidélité : la base reconstruite depuis le dépôt est-elle identique
# à la base réelle ?
#
# Rejoue les migrations du dépôt sur un PostgreSQL jetable, puis compare son
# schéma à celui d'apimanga, et la liste de leurs extensions avec leurs
# versions. Un diff vide signifie que le dépôt sait reconstruire la base. Un
# diff non vide signifie que la baseline ment — ce contrôle existe pour que ça
# se voie.
#
# Hors des migrations ATTENDUES EN ATTENTE en production : la liste de l'état
# d'apimanga (`verification/migrations_en_attente.tsv`), lue par le même moyen
# (`verification/migrations_en_attente.py`, chargé par `CONTROLE_ATTENTES`). La
# référence ne les porte pas, volontairement : elles ne sont pas rejouées. Le
# rejeu ne retranche qu'une fin de liste (`migrate.py up --target`) : une
# attente suivie d'une migration rejouée est refusée. Une migration absente de
# la référence SANS être listée est rejouée ; le diff la montre si elle touche
# les schémas comparés (SCHEMAS : manga, bench, staging), pas sinon.
#
#   bash outils/fidelite.sh [DSN_REFERENCE]
#
# DSN_REFERENCE par défaut : la base apimanga locale.
# Nécessite Docker (base jetable) et le client pg_dump.
set -euo pipefail

REFERENCE="${1:-postgresql://postgres@localhost:5432/apimanga}"
SCHEMAS=(-n manga -n bench -n staging)

RACINE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# PostgreSQL 16 + pgvector 0.6.0 (la version d'apimanga), épinglée par digest :
# l'empreinte n'est écrite qu'une fois, dans le harnais des tests
# (harnais_tests/__init__.py, IMAGE_POSTGRES), et lue ici.
IMAGE="${IMAGE_POSTGRES:-$(awk '/^IMAGE_POSTGRES = \(/ { f = 1; next }
    f && /^\)/ { exit } f { gsub(/[ "]/, ""); printf "%s", $0 }' "$RACINE/harnais_tests/__init__.py")}"
[[ $IMAGE == *@sha256:* ]] || { echo "image introuvable dans harnais_tests/__init__.py" >&2; exit 1; }

# La dernière migration rejouée, et les attentes écartées — avant tout conteneur.
ATTENTES="${CONTROLE_ATTENTES:-$RACINE/../verification/migrations_en_attente.py}"
PLAN="$(cd "$RACINE" && CONTROLE_ATTENTES="$ATTENTES" uv run python - <<'PY'
import importlib.util
import os
import sys

import migrate

spec = importlib.util.spec_from_file_location("attentes", os.environ["CONTROLE_ATTENTES"])
assert spec is not None and spec.loader is not None
attentes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(attentes)
attendues = attentes.lire()
versions = [m.version for m in migrate.decouvrir()]
rejouees = [v for v in versions if v not in attendues]
if not rejouees or rejouees != versions[: len(rejouees)]:
    sys.exit(
        "migrations en attente qui ne sont pas les dernières du dépôt ("
        + ", ".join(sorted(attendues))
        + ") : le rejeu ne peut pas les écarter"
    )
ecartees = ", ".join(v for v in versions if v in attendues) or "aucune"
print(f"{rejouees[-1]}\t{ecartees}")
PY
)"
IFS=$'\t' read -r CIBLE ECARTEES <<<"$PLAN"
echo "=== rejeu jusqu'à $CIBLE ; en attente en production, non rejouées : $ECARTEES ==="

TRAVAIL="$(mktemp -d)"
NOM="fidelite-$$"

nettoyer() {
    docker rm -f "$NOM" >/dev/null 2>&1 || true
    rm -rf "$TRAVAIL"
}
trap nettoyer EXIT

echo "=== base jetable ($IMAGE) ==="
docker run --rm -d --name "$NOM" -e POSTGRES_PASSWORD=postgres -p 0:5432 "$IMAGE" >/dev/null
PORT="$(docker inspect "$NOM" --format '{{(index .NetworkSettings.Ports "5432/tcp" 0).HostPort}}')"
for _ in $(seq 1 60); do
    docker exec "$NOM" pg_isready -U postgres >/dev/null 2>&1 && break
    sleep 0.3
done
sleep 1
JETABLE="postgresql://postgres:postgres@127.0.0.1:$PORT/postgres"

echo "=== rejeu du dépôt sur base vierge ==="
(cd "$RACINE" && DATABASE_URL="$JETABLE" uv run python migrate.py up --target "$CIBLE")
(cd "$RACINE" && DATABASE_URL="$JETABLE" uv run python migrate.py status)

# Le même binaire pg_dump des deux côtés : seul le contenu doit différer.
normaliser() {
    # Hors commentaires (dont la version serveur et la date du dump),
    # méta-commandes psql, préambule SET, lignes vides.
    grep -vE '^--' \
        | grep -vE '^\\(restrict|unrestrict) ' \
        | grep -vE '^(SET |SELECT pg_catalog\.set_config)' \
        | grep -vE '^\s*$'
}

pg_dump "$REFERENCE" --schema-only --no-owner --no-privileges "${SCHEMAS[@]}" \
    | normaliser > "$TRAVAIL/reference.sql"
pg_dump "$JETABLE" --schema-only --no-owner --no-privileges "${SCHEMAS[@]}" \
    | normaliser > "$TRAVAIL/jetable.sql"

# Les extensions vivent dans `public` (ou `pg_catalog`) : `pg_dump -n` ne les
# montre pas. Sans cette comparaison, une base reconstruite SANS `vector`
# passait le diff — c'était le cas jusqu'à la migration 020.
extensions() {
    psql "$1" -X --no-psqlrc -At -c \
        "SELECT extname || ' ' || extversion || ' ' || extnamespace::regnamespace
           FROM pg_extension ORDER BY extname"
}
extensions "$REFERENCE" > "$TRAVAIL/extensions_reference.txt"
extensions "$JETABLE" > "$TRAVAIL/extensions_jetable.txt"

echo
echo "=== diff de fidélité ==="
echo "  référence : $(wc -l < "$TRAVAIL/reference.sql") lignes"
echo "  jetable   : $(wc -l < "$TRAVAIL/jetable.sql") lignes"
echo "  extensions (nom, version, schéma) :"
sed 's/^/    /' "$TRAVAIL/extensions_reference.txt"

ecarts=0
diff -u "$TRAVAIL/reference.sql" "$TRAVAIL/jetable.sql" > "$TRAVAIL/diff.txt" || ecarts=1
diff -u "$TRAVAIL/extensions_reference.txt" "$TRAVAIL/extensions_jetable.txt" \
    > "$TRAVAIL/diff_extensions.txt" || ecarts=1

if [ "$ecarts" -eq 0 ]; then
    echo "  ✅ DIFF VIDE — le dépôt reconstruit fidèlement la base de référence,"
    echo "     extensions et versions comprises."
    exit 0
fi

echo "  ❌ ÉCARTS — le dépôt ne reconstruit PAS la base de référence :"
sed 's/^/    /' "$TRAVAIL/diff.txt" "$TRAVAIL/diff_extensions.txt"
exit 1
