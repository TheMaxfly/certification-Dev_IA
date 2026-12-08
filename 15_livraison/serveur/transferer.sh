#!/usr/bin/env bash
# Le transfert vers le serveur : les images, les rôles, la base et les fichiers hors
# dépôt que la pile exige, du poste vers le serveur que `installer_hote.sh` a installé.
#
#   TRANSFERT_SOURCE=<clone du poste qui porte les fichiers hors dépôt> \
#     bash 15_livraison/serveur/transferer.sh <étape> [<étape>…]
#
# Joué SUR LE POSTE, dans la version commitée. Les étapes se jouent une à une, dans cet
# ordre :
#
#   verifier   rien ne tourne au poste ; au serveur, ni la base ni un rôle retenu ; les
#              Compose du clone du serveur sont ceux de cet arbre ; la place
#   temoin     les empreintes de verification/etat_apimanga.tsv, jouées sur le poste
#   images     les images construites par les Compose de la pile : docker save → docker
#              load, un seul flux SSH, sans fichier ; empreintes égales des deux côtés
#   publiques  les images publiques des Compose, tirées au serveur par leur empreinte
#   pgpass     ~/.pgpass du serveur : les seules entrées de postgres et de verif_lecture
#   roles      les rôles retenus (pg_dumpall --roles-only, filtré), chargés au serveur
#              dans une seule transaction
#   base       pg_dump -Fc en flux (empreinte en route, relue à l'arrivée), createdb
#              depuis template0, pg_restore --exit-on-error, ANALYZE, puis ce que
#              pg_restore sans --create ne porte pas : droits, réglages, commentaire et
#              limite de connexions de la base, lus sur le poste
#   fichiers   les fichiers d'environnement et les secrets des Compose, modes conservés
#   adapter    HOTE_UID et HOTE_GID du serveur, par leur nom
#   modele     le cache du modèle : la seule révision épinglée par le module 09
#   sonde      l'échantillon de la sonde ; son journal, créé vide
#   preuve     la base du serveur contre celle du poste, ligne par ligne
#   nettoyer   le dump supprimé du serveur
#
# Deux étapes de plus, hors du transfert initial, à chaque livraison au serveur :
#
#   journaux   les journaux que `livrer` a écrits au serveur (non suivis dans son clone),
#              copiés dans 15_livraison/journal/ du poste, empreinte égale des deux
#              côtés ; les lignes ajoutées à l'index du serveur, ajoutées à celui du poste
#              s'il ne les a pas. Ensuite : les commiter, poser l'étiquette suivante.
#   clone      TRANSFERT_ETIQUETTE=<étiquette> : le clone du serveur remis au propre et
#              avancé à l'étiquette (avance rapide seulement), si chaque journal du
#              serveur est au poste ET dans l'étiquette à la même empreinte, et chaque
#              ligne ajoutée à l'index dans l'index de l'étiquette ; sinon refus, rien
#              n'est retiré. Un autre écart du clone arrête aussi.
#
# Une seule connexion SSH, multiplexée : TRANSFERT_SSH_CONTROLE nomme la socket d'une
# connexion maîtresse déjà ouverte, sinon le script ouvre la sienne et la ferme.
#
# CE QUE LE SCRIPT NE FAIT PAS : il ne lève rien (aucune commande de livraison, aucun
# Compose, aucun conteneur) ; il n'écrit jamais dans la base du poste (sessions en
# lecture seule) ; il ne supprime jamais une base ni un rôle, et refuse si la base
# existe déjà au serveur. Au clone du serveur, il ne retire que des journaux dont le
# poste et l'étiquette portent une copie identique (étape clone). Il n'affiche, n'écrit au journal ni ne garde aucune valeur
# secrète : les fichiers secrets sont copiés par leur chemin et comparés par empreinte
# (« identique » ou « différent ») ; la sortie d'erreur des commandes qui les manipulent
# est masquée (l'étape et le code de sortie seulement) ; le dump des rôles ne vit que
# dans un dossier privé du poste, supprimé aussitôt, et sur l'entrée de psql au serveur.
# Seule commande sous sudo, au serveur : `sudo -n -u postgres psql` (authentification
# peer). Au poste, aucune : le rôle postgres de la base, par TCP et ~/.pgpass.

set -euo pipefail
umask 077

# --- Réglages -----------------------------------------------------------------------

ICI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPOT="$(cd "$ICI/../.." && pwd)"
SOURCE="${TRANSFERT_SOURCE:-$DEPOT}"
HOTE="${TRANSFERT_HOTE:-senpai}"
CONTROLE="${TRANSFERT_SSH_CONTROLE:-}"

# Au serveur, relatifs au dossier personnel de l'utilisateur.
CLONE_SERVEUR="certification-Dev_IA"
DOSSIER_DUMP="transfert"
CACHE_SERVEUR=".cache/huggingface/hub"
# Les journaux de `livrer`, relatifs au clone ; l'étiquette de l'étape clone.
DOSSIER_JOURNAL="15_livraison/journal"
INDEX_JOURNAL="$DOSSIER_JOURNAL/index.md"
ETIQUETTE_CLONE="${TRANSFERT_ETIQUETTE:-}"

BASE="apimanga"
UID_SERVEUR="1001"
GID_SERVEUR="1002"
# En dessous, arrêt : la place libre du serveur ne passe jamais sous 8 Go.
PLACE_MINIMALE=8000000000

# Les rôles retenus (décision de Max, arrêt 1) : postgres, les rôles qui portent les
# droits dans la base, et les rôles de connexion qui les portent par appartenance.
ROLES_RETENUS=(postgres app_rw manga_ro modele_ro verif_ro app_conseiller manga_api modele_api verif_lecture)
# Les deux projets Compose de `livrer` au poste : la production et le staging.
PROJETS=(api-modele senpai-staging)

# Les fichiers hors dépôt des Compose, relatifs au clone : les fichiers d'environnement
# que `livrer` passe à Compose, puis les secrets montés (défauts des Compose, aucune
# variable ne les déplace au poste).
FICHIERS_ENV=(11_api_modele/.env 12_application/.env 02_api_manga/.env 13_monitorage/.env)
FICHIERS_SECRETS=(
  11_api_modele/.pgpass.conteneur
  12_application/.pgpass.conteneur
  02_api_manga/.pgpass.conteneur
  13_monitorage/.secrets/grafana_mot_de_passe
  13_monitorage/.secrets/smtp_mot_de_passe
  13_monitorage/.secrets/pgpass_lecture
)
DOSSIER_SECRETS="13_monitorage/.secrets"
ECHANTILLON="09_service_embedding/mesures/equivalence/encodage_3.json"
JOURNAL_SONDE="09_service_embedding/mesures/equivalence/journal_sonde.jsonl"
CONFIG_MODELE="09_service_embedding/config/embeddinggemma.env"
# Les Compose et le fichier de cible que le serveur lèvera : ceux de cet arbre.
FICHIERS_PILE=(
  11_api_modele/docker-compose.yml
  11_api_modele/compose.cpu.yml
  12_application/compose.yaml
  13_monitorage/compose.yaml
  15_livraison/hotes/serveur.compose.yaml
  15_livraison/cibles/production.env
)

# Chaque rôle de connexion retenu, et le fichier de mots de passe transféré qu'il
# emploie (au serveur : ~ pour ~/.pgpass, sinon relatif au clone).
CONNEXIONS=(
  "postgres ~/.pgpass"
  "verif_lecture ~/.pgpass"
  "verif_lecture 13_monitorage/.secrets/pgpass_lecture"
  "modele_api 11_api_modele/.pgpass.conteneur"
  "manga_api 02_api_manga/.pgpass.conteneur"
  "app_conseiller 12_application/.pgpass.conteneur"
)

# --- Journal ------------------------------------------------------------------------

journal() {
  printf '%s  %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"
}

fait() {
  journal "fait : $*"
}

deja() {
  journal "déjà : $*"
}

echec() {
  journal "ÉCHEC : $*" >&2
  exit 1
}

# --- Le dossier de travail du poste, privé ------------------------------------------

TRAVAIL=""
CONTROLE_PROPRE=""
SSH_OPTIONS=()

preparer() {
  TRAVAIL="$(mktemp -d)"
  if [[ -z $CONTROLE ]]; then
    CONTROLE_PROPRE="$(mktemp -d)"
    CONTROLE="$CONTROLE_PROPRE/maitre"
  fi
  SSH_OPTIONS=(-o ControlMaster=auto -o "ControlPath=$CONTROLE" -o ControlPersist=600
    -o BatchMode=yes -o ServerAliveInterval=30)
}

finir() {
  [[ -n $TRAVAIL ]] && rm -rf "$TRAVAIL"
  if [[ -n $CONTROLE_PROPRE ]]; then
    ssh "${SSH_OPTIONS[@]}" -O exit "$HOTE" >/dev/null 2>&1 || true
    rm -rf "$CONTROLE_PROPRE"
  fi
}

# --- Les commandes ------------------------------------------------------------------

# serveur <commande> : une commande au serveur, par la connexion maîtresse.
serveur() {
  # shellcheck disable=SC2029  # la commande est écrite ici, développée au serveur
  ssh "${SSH_OPTIONS[@]}" "$HOTE" "$@"
}

# psql_poste <rôle> [argument…] : SQL sur l'entrée standard, base du poste, session en
# lecture seule ; une colonne par ligne, sans en-tête.
psql_poste() {
  local role=$1
  shift
  PGOPTIONS='-c default_transaction_read_only=on' \
    psql -w -X -q -A -t -v ON_ERROR_STOP=1 -h localhost -p 5432 -U "$role" -d "$BASE" "$@" -f -
}

# psql_serveur <rôle> <base> <lecture|ecriture> [argument…] : SQL sur l'entrée standard,
# au serveur, par TCP (mot de passe : ~/.pgpass du serveur).
psql_serveur() {
  local role=$1 base=$2 mode=$3 options=""
  shift 3
  [[ $mode == lecture ]] && options="PGOPTIONS='-c default_transaction_read_only=on' "
  serveur "${options}psql -w -X -q -A -t -v ON_ERROR_STOP=1 -h localhost -p 5432 -U $role -d $base $(arguments "$@")-f -"
}

# psql_superviseur [argument…] : la seule commande sous sudo du script, au serveur (sans
# mot de passe demandé : -n refuse plutôt que d'attendre).
psql_superviseur() {
  serveur "cd /tmp && sudo -n -u postgres psql -X -q -A -t -v ON_ERROR_STOP=1 -d postgres $(arguments "$@")-f -"
}

# lecture <poste|serveur> <rôle> [argument…] : une session en lecture seule sur la base.
lecture() {
  local cote=$1 role=$2
  shift 2
  if [[ $cote == poste ]]; then
    psql_poste "$role" "$@"
  else
    psql_serveur "$role" "$BASE" lecture "$@"
  fi
}

# compter <fichier> : laisse passer le flux, écrit « <sha256> <octets> » dans le fichier.
compter() {
  python3 -I -c '
import hashlib, sys
h, n = hashlib.sha256(), 0
entree, sortie = sys.stdin.buffer, sys.stdout.buffer
while bloc := entree.read(1 << 20):
    h.update(bloc)
    n += len(bloc)
    sortie.write(bloc)
sortie.flush()
with open(sys.argv[1], "w", encoding="utf-8") as f:
    f.write(f"{h.hexdigest()} {n}\n")
' "$1"
}

# arguments <argument…> : les arguments, protégés pour le shell du serveur ; rien sans
# argument.
arguments() {
  (($# == 0)) || printf '%q ' "$@"
}

liste_sql() {
  local r sortie=""
  for r in "${ROLES_RETENUS[@]}"; do
    sortie+="${sortie:+, }'$r'"
  done
  printf '%s' "$sortie"
}

place_serveur() {
  serveur "df -B1 --output=avail / | tail -1" | tr -d ' '
}

# exiger_place <octets> <quoi> : la place libre après l'ajout reste au-dessus du seuil.
exiger_place() {
  local libre
  libre="$(place_serveur)"
  ((libre - $1 >= PLACE_MINIMALE)) ||
    echec "place : $libre octets libres au serveur, $2 en demande $1 ; la place passerait sous 8 Go"
  journal "place : $libre octets libres au serveur ; $2 : $1 octets estimés"
}

# --- Les préalables -----------------------------------------------------------------

sessions_poste() {
  psql_poste verif_lecture <<<"SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid();"
}

exiger_poste_arrete() {
  local projet n
  for projet in "${PROJETS[@]}"; do
    n="$(docker ps --filter "label=com.docker.compose.project=$projet" --format '{{.Names}}' | wc -l)" ||
      echec "poste : docker ps, code $?"
    [[ $n == 0 ]] || echec "poste : le projet $projet a $n conteneurs en marche (production et staging restent arrêtés)"
  done
  n="$(sessions_poste)" || echec "poste : sessions sur $BASE illisibles, code $?"
  [[ $n == 0 ]] || echec "poste : $n autres sessions ouvertes sur $BASE"
  journal "poste : aucun conteneur en marche des projets ${PROJETS[*]}, aucune autre session sur $BASE"
}

exiger_base_absente() {
  local n
  n="$(psql_superviseur <<<"SELECT count(*) FROM pg_database WHERE datname = '$BASE';")" ||
    echec "serveur : existence de la base illisible, code $?"
  [[ $n == 0 ]] || echec "serveur : la base $BASE existe déjà ; arrêt (le script ne supprime jamais une base)"
  journal "serveur : la base $BASE n'existe pas"
}

exiger_roles_absents() {
  local n
  n="$(psql_superviseur <<<"SELECT count(*) FROM pg_roles WHERE rolname IN ($(liste_sql)) AND rolname <> 'postgres';")" ||
    echec "serveur : rôles illisibles, code $?"
  [[ $n == 0 ]] || echec "serveur : $n rôles retenus existent déjà ; arrêt"
  journal "serveur : aucun des rôles retenus, hors postgres"
}

exiger_fichiers_source() {
  local f
  for f in "${FICHIERS_ENV[@]}" "${FICHIERS_SECRETS[@]}" "$ECHANTILLON"; do
    [[ -f $SOURCE/$f ]] || echec "poste : fichier exigé absent : $f"
  done
  journal "poste : les $((${#FICHIERS_ENV[@]} + ${#FICHIERS_SECRETS[@]} + 1)) fichiers exigés sont présents"
}

exiger_pile_identique() {
  local f local_sha distant
  for f in "${FICHIERS_PILE[@]}"; do
    local_sha="$(sha256sum <"$DEPOT/$f" | cut -d' ' -f1)"
    distant="$(serveur "sha256sum < $CLONE_SERVEUR/$f | cut -d' ' -f1")"
    [[ $distant == "$local_sha" ]] || echec "serveur : $f diffère de cet arbre"
  done
  journal "serveur : Compose et cible production du clone identiques à cet arbre (${#FICHIERS_PILE[@]} fichiers)"
}

# --- verifier -----------------------------------------------------------------------

etape_verifier() {
  exiger_poste_arrete
  exiger_fichiers_source
  journal "serveur : $(serveur 'hostname; id -u; id -g' | tr '\n' ' ')(nom, uid, gid)"
  local n
  n="$(serveur "docker ps -a --format '{{.Label \"com.docker.compose.project\"}}' | grep -cxE 'api-modele|senpai-staging' || true")"
  [[ $n == 0 ]] || echec "serveur : $n conteneurs du projet"
  journal "serveur : aucun conteneur du projet"
  exiger_pile_identique
  exiger_base_absente
  exiger_roles_absents
  journal "serveur : $(place_serveur) octets libres"
}

# --- temoin -------------------------------------------------------------------------

# Les requêtes de l'état de référence, lues dans verification/etat_apimanga.sh.
sql_etat() {
  sed -n "/^  sql <<'SQL'\$/,/^SQL\$/p" "$DEPOT/verification/etat_apimanga.sh" | sed '1d;$d'
}

SQL_MIGRATIONS="SELECT '-' || E'\t' || 'migrations' || E'\t' || count(*) || E'\t' ||
  encode(sha256(convert_to(coalesce(string_agg(version || E'\t' || checksum || E'\n', ''
  ORDER BY version COLLATE \"C\"), ''), 'UTF8')), 'hex') FROM public.schema_migrations;"

# empreintes <poste|serveur> : les lignes de verification/etat_apimanga.tsv, recalculées
# (hors « migrations_egales_aux_fichiers », qui compare aux fichiers du dépôt).
empreintes() {
  local cote=$1 c
  for c in v1 v2; do
    lecture "$cote" verif_lecture -v "corpus=$c" <"$DEPOT/database/outils/empreintes_corpus.sql" |
      tr '|' '\t' |
      awk -F'\t' -v c="$c" 'NF { if ($1 == "eval_mesures") { if (c == "v1") print "-\t" $0 } else print c "\t" $0 }'
  done
  sql_etat | lecture "$cote" verif_lecture | tr '|' '\t' | sed '/^$/d'
  lecture "$cote" verif_lecture <<<"$SQL_MIGRATIONS"
}

reference() {
  grep -vE '^(#|$)' "$DEPOT/verification/etat_apimanga.tsv" | grep -vE $'^-\tmigrations_egales_aux_fichiers\t'
}

# contre_reference <poste|serveur> : ses empreintes contre la référence ; 0 si égales.
contre_reference() {
  empreintes "$1" >"$TRAVAIL/empreintes_$1"
  reference >"$TRAVAIL/reference"
  if diff <(LC_ALL=C sort "$TRAVAIL/reference") <(LC_ALL=C sort "$TRAVAIL/empreintes_$1") >"$TRAVAIL/diff_$1"; then
    journal "empreintes $1 : identiques à verification/etat_apimanga.tsv ($(wc -l <"$TRAVAIL/reference") lignes)"
    return 0
  fi
  journal "empreintes $1 : DIFFÉRENTES de verification/etat_apimanga.tsv"
  sed 's/^/    /' "$TRAVAIL/diff_$1"
  return 1
}

etape_temoin() {
  contre_reference poste || echec "témoin : la base du poste n'est pas à l'état de référence"
}

# --- images -------------------------------------------------------------------------

# Les images que les Compose de la pile construisent : `image: <nom>:<version>`, sans
# registre ni empreinte.
images_projet() {
  grep -hoE '^    image: [a-z][a-z0-9-]*:[0-9][^@/[:space:]]*$' \
    "$DEPOT/11_api_modele/docker-compose.yml" "$DEPOT/12_application/compose.yaml" \
    "$DEPOT/13_monitorage/compose.yaml" | sed 's/^    image: //'
}

# Les images publiques que le serveur lève : celles des Compose épinglées par empreinte,
# le service d'embedding pris dans le mode processeur.
images_publiques() {
  grep -hoE 'image: [^[:space:]]+@sha256:[0-9a-f]{64}' \
    "$DEPOT/11_api_modele/compose.cpu.yml" "$DEPOT/13_monitorage/compose.yaml" | sed 's/^image: //'
}

empreinte_image_serveur() {
  serveur "docker image inspect --format '{{.Id}}' $1 2>/dev/null || true"
}

etape_images() {
  local images manquent=() i id distant octets=0 t0
  mapfile -t images < <(images_projet)
  ((${#images[@]} > 0)) || echec "images : aucune image construite lue dans les Compose"
  declare -A attendue
  for i in "${images[@]}"; do
    id="$(docker image inspect --format '{{.Id}}' "$i" 2>/dev/null)" || echec "images : $i absente du poste"
    attendue[$i]=$id
    distant="$(empreinte_image_serveur "$i")"
    if [[ $distant == "$id" ]]; then
      deja "$i au serveur, $id"
    elif [[ -n $distant ]]; then
      echec "images : $i au serveur avec une autre empreinte ($distant ; poste $id)"
    else
      manquent+=("$i")
      octets=$((octets + $(docker image inspect --format '{{.Size}}' "$i")))
    fi
  done
  if ((${#manquent[@]} > 0)); then
    # .Size est le contenu compressé ; au poste, chaque image en occupe 4,3 fois plus.
    exiger_place $((octets * 5)) "images du projet"
    t0="$(date +%s)"
    docker save "${manquent[@]}" | compter "$TRAVAIL/images.empreinte" | serveur "docker load" | sed 's/^/    /' ||
      echec "images : docker save ou docker load, code $?"
    fait "${#manquent[@]} images transférées en un flux, $(cut -d' ' -f2 "$TRAVAIL/images.empreinte") octets, $(($(date +%s) - t0)) s"
  fi
  for i in "${images[@]}"; do
    distant="$(empreinte_image_serveur "$i")"
    [[ $distant == "${attendue[$i]}" ]] ||
      echec "images : $i — empreinte à l'arrivée ${distant:-absente}, au poste ${attendue[$i]}"
    journal "images : $i — poste ${attendue[$i]} — serveur $distant — identique"
  done
}

# --- publiques ----------------------------------------------------------------------

etape_publiques() {
  local images i t0
  mapfile -t images < <(images_publiques)
  ((${#images[@]} > 0)) || echec "publiques : aucune image épinglée lue dans les Compose"
  exiger_place 4000000000 "images publiques"
  for i in "${images[@]}"; do
    if serveur "docker image inspect $i >/dev/null 2>&1"; then
      deja "$i"
      continue
    fi
    t0="$(date +%s)"
    serveur "docker pull -q $i" >/dev/null ||
      echec "publiques : tirage refusé pour $i (identifiant demandé ?) ; arrêt"
    serveur "docker image inspect $i >/dev/null 2>&1" || echec "publiques : $i absente après le tirage"
    fait "$i tirée par son empreinte, $(($(date +%s) - t0)) s"
  done
}

# --- pgpass -------------------------------------------------------------------------

# Sur l'entrée, un fichier de mots de passe ; sur la sortie, les seules entrées retenues,
# lignes entières : hôte localhost, port 5432 (ou *), postgres pour la base et pour la
# base d'entretien, verif_lecture pour la base.
filtre_pgpass() {
  awk -F: '$1 == "localhost" && ($2 == "5432" || $2 == "*") &&
    (($4 == "postgres" && ($3 == "apimanga" || $3 == "postgres")) ||
     ($4 == "verif_lecture" && $3 == "apimanga"))'
}

etape_pgpass() {
  local source="$HOME/.pgpass" n local_sha distant
  [[ -f $source ]] || echec "pgpass : ~/.pgpass absent au poste"
  n="$(filtre_pgpass <"$source" 2>/dev/null | wc -l)" || echec "pgpass : code $?"
  [[ $n -eq 3 ]] || echec "pgpass : $n entrées retenues au lieu de 3"
  journal "pgpass : entrées retenues (hôte:port:base:rôle) : $(filtre_pgpass <"$source" 2>/dev/null | cut -d: -f1-4 | tr '\n' ' ')"
  local_sha="$(filtre_pgpass <"$source" 2>/dev/null | sha256sum | cut -d' ' -f1)" || echec "pgpass : code $?"
  distant="$(serveur 'if [ -e ~/.pgpass ]; then sha256sum < ~/.pgpass | cut -d" " -f1; fi' 2>/dev/null)" ||
    echec "pgpass : code $?"
  if [[ -n $distant ]]; then
    [[ $distant == "$local_sha" ]] || echec "pgpass : ~/.pgpass présent au serveur et différent ; il n'est pas réécrit"
    deja "pgpass : ~/.pgpass du serveur, identique"
  else
    filtre_pgpass <"$source" 2>/dev/null |
      serveur 'umask 077 && cat > ~/.pgpass.transfert && chmod 600 ~/.pgpass.transfert && mv ~/.pgpass.transfert ~/.pgpass' 2>/dev/null ||
      echec "pgpass : code $?"
    fait "pgpass : ~/.pgpass du serveur écrit"
  fi
  distant="$(serveur 'sha256sum < ~/.pgpass | cut -d" " -f1; stat -c "%a %U" ~/.pgpass' 2>/dev/null)" || echec "pgpass : code $?"
  [[ ${distant%%$'\n'*} == "$local_sha" ]] || echec "pgpass : ~/.pgpass du serveur différent"
  journal "pgpass : ~/.pgpass du serveur — identique — mode et propriétaire : ${distant#*$'\n'}"
}

# --- roles --------------------------------------------------------------------------

# Sur l'entrée, `pg_dumpall --roles-only` ; sur la sortie, les seuls rôles retenus : leur
# création (sauf postgres, qui existe), leurs attributs et mot de passe, leurs réglages,
# leurs appartenances entre eux. Les réglages par base viennent avec la base.
filtre_roles() {
  local motif
  motif="$(IFS='|'; printf '%s' "${ROLES_RETENUS[*]}")"
  awk -v r="^($motif)\$" '
    $1 == "CREATE" && $2 == "ROLE" { nom = $3; sub(/;$/, "", nom); if (nom ~ r && nom != "postgres") print; next }
    $1 == "ALTER" && $2 == "ROLE" && ($4 == "WITH" || $4 == "SET") { if ($3 ~ r) print; next }
    $1 == "GRANT" && $3 == "TO" { membre = $4; sub(/;$/, "", membre); if ($2 ~ r && membre ~ r) print; next }'
}

compter_roles() {
  awk '$1 == "CREATE" { c++ } $1 == "ALTER" && $4 == "WITH" { w++ } $1 == "ALTER" && $4 == "SET" { s++ }
    $1 == "GRANT" { g++ } END { printf "%d %d %d %d\n", c, w, s, g }'
}

roles_attendus() {
  local l
  l="$(liste_sql)"
  psql_poste verif_lecture <<SQL
SELECT concat_ws(' ',
  (SELECT count(*) FROM pg_roles WHERE rolname IN ($l) AND rolname <> 'postgres'),
  (SELECT count(*) FROM pg_roles WHERE rolname IN ($l)),
  (SELECT coalesce(sum(array_length(s.setconfig, 1)), 0) FROM pg_db_role_setting s
     JOIN pg_roles r ON r.oid = s.setrole WHERE s.setdatabase = 0 AND r.rolname IN ($l)),
  (SELECT count(*) FROM pg_auth_members a JOIN pg_roles r ON r.oid = a.roleid
     JOIN pg_roles m ON m.oid = a.member WHERE r.rolname IN ($l) AND m.rolname IN ($l)));
SQL
}

etape_roles() {
  exiger_roles_absents
  local attendus lus code n fichier="$TRAVAIL/roles.sql"
  attendus="$(roles_attendus)"
  [[ ${attendus#* } == "${#ROLES_RETENUS[@]} "* ]] || echec "roles : les rôles retenus n'existent pas tous au poste"
  pg_dumpall -w -h localhost -p 5432 -U postgres -l "$BASE" --roles-only 2>/dev/null | filtre_roles >"$fichier" ||
    { code=$?; rm -f "$fichier"; echec "roles : code $code"; }
  lus="$(compter_roles <"$fichier")"
  [[ $lus == "$attendus" ]] || { rm -f "$fichier"; echec "roles : lu $lus, attendu $attendus (création, attributs, réglages, appartenances)"; }
  journal "roles : $lus (création, attributs, réglages, appartenances), égal au catalogue du poste"
  psql_superviseur -1 -v VERBOSITY=terse <"$fichier" >/dev/null 2>&1 || { code=$?; rm -f "$fichier"; echec "roles : chargement refusé, code $code"; }
  rm -f "$fichier"
  fait "rôles chargés en une transaction ; le dump des rôles est supprimé au poste, il n'a jamais été écrit au serveur"
  n="$(psql_superviseur <<<"SELECT count(*) FROM pg_roles WHERE rolname IN ($(liste_sql));")"
  [[ $n -eq ${#ROLES_RETENUS[@]} ]] || echec "roles : $n rôles retenus au serveur au lieu de ${#ROLES_RETENUS[@]}"
  psql_serveur postgres postgres lecture <<<"SELECT 1;" >/dev/null 2>&1 ||
    echec "roles : postgres ne se connecte pas par TCP avec ~/.pgpass (code $?)"
  journal "roles : ${#ROLES_RETENUS[@]} rôles au serveur ; postgres se connecte par TCP avec le ~/.pgpass transféré"
}

# --- base ---------------------------------------------------------------------------

# Ce que pg_restore sans --create ne porte pas, lu sur le poste : les droits de la base
# (dans leur ordre : l'ACL par défaut, puis les ajouts), sa limite de connexions, ses
# réglages et ceux des rôles en elle, son commentaire. Une instruction par ligne.
# L'ACL qu'une base reçoit à sa création, pour PUBLIC et pour son propriétaire.
droits_par_defaut() {
  if [[ $1 == PUBLIC ]]; then echo "TEMPORARY CONNECT"; else echo "CREATE TEMPORARY CONNECT"; fi
}

joindre() {
  local sortie="" p
  for p in "$@"; do sortie+="${sortie:+, }$p"; done
  printf '%s' "$sortie"
}

sql_niveau_base() {
  local lignes proprietaire="" grantee grantor privilege transmissible dba p n_acl=0
  local -a ordre=()
  local -A simples=() transmissibles=() vus=()
  lignes="$(psql_poste verif_lecture <<'SQL'
SELECT concat_ws(E'\t', CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(a.grantee)) END,
  quote_ident(pg_get_userbyid(a.grantor)), a.privilege_type, a.is_grantable, quote_ident(pg_get_userbyid(d.datdba)))
FROM pg_database d, aclexplode(d.datacl) WITH ORDINALITY AS a(grantor, grantee, privilege_type, is_grantable, n)
WHERE d.datname = current_database() ORDER BY a.n;
SQL
)"
  if [[ -n $lignes ]]; then
    # (read vide ses variables à la fin du flux : le propriétaire est gardé à part.)
    while IFS=$'\t' read -r grantee grantor privilege transmissible dba; do
      proprietaire=$dba
      [[ $grantor == "$proprietaire" ]] || echec "base : un droit accordé par $grantor, pas par le propriétaire $proprietaire"
      [[ -n ${vus[$grantee]:-} ]] || { ordre+=("$grantee"); vus[$grantee]=1; }
      if [[ $transmissible == t ]]; then
        transmissibles[$grantee]+=" $privilege"
      else
        simples[$grantee]+=" $privilege"
      fi
    done <<<"$lignes"
    # PUBLIC et le propriétaire gardent leur place en tête de l'ACL par défaut : on leur
    # retire ce que le poste n'a pas, on leur ajoute ce qu'il a de plus.
    for grantee in PUBLIC "$proprietaire"; do
      for p in $(droits_par_defaut "$grantee"); do
        if [[ " ${simples[$grantee]:-} ${transmissibles[$grantee]:-} " != *" $p "* ]]; then
          printf 'REVOKE %s ON DATABASE %s FROM %s;\n' "$p" "$BASE" "$grantee"
          n_acl=$((n_acl + 1))
        fi
      done
    done
    # Les autres, ajoutés dans l'ordre du poste.
    for grantee in "${ordre[@]}"; do
      if [[ $grantee == PUBLIC || $grantee == "$proprietaire" ]]; then
        for p in ${simples[$grantee]:-}; do
          if [[ " $(droits_par_defaut "$grantee") " != *" $p "* ]]; then
            printf 'GRANT %s ON DATABASE %s TO %s;\n' "$p" "$BASE" "$grantee"
            n_acl=$((n_acl + 1))
          fi
        done
        continue
      fi
      if [[ -n ${simples[$grantee]:-} ]]; then
        # shellcheck disable=SC2086  # la liste des droits, un mot par droit
        printf 'GRANT %s ON DATABASE %s TO %s;\n' "$(joindre ${simples[$grantee]})" "$BASE" "$grantee"
        n_acl=$((n_acl + 1))
      fi
      if [[ -n ${transmissibles[$grantee]:-} ]]; then
        # shellcheck disable=SC2086  # idem
        printf 'GRANT %s ON DATABASE %s TO %s WITH GRANT OPTION;\n' "$(joindre ${transmissibles[$grantee]})" "$BASE" "$grantee"
        n_acl=$((n_acl + 1))
      fi
    done
    # Une ACL égale au défaut, mais écrite : un droit déjà tenu la matérialise.
    ((n_acl > 0)) || printf 'GRANT CONNECT ON DATABASE %s TO PUBLIC;\n' "$BASE"
  fi
  psql_poste verif_lecture <<'SQL'
SELECT format('ALTER DATABASE %I CONNECTION LIMIT %s;', datname, datconnlimit)
FROM pg_database WHERE datname = current_database() AND datconnlimit <> -1;
SELECT CASE WHEN s.setrole = 0
  THEN format('ALTER DATABASE %I SET %s TO %L;', d.datname, split_part(c, '=', 1), substr(c, strpos(c, '=') + 1))
  ELSE format('ALTER ROLE %I IN DATABASE %I SET %s TO %L;', r.rolname, d.datname, split_part(c, '=', 1),
              substr(c, strpos(c, '=') + 1)) END
FROM pg_db_role_setting s JOIN pg_database d ON d.oid = s.setdatabase
  LEFT JOIN pg_roles r ON r.oid = s.setrole, unnest(s.setconfig) AS c
WHERE d.datname = current_database() ORDER BY s.setrole, c;
SELECT format('COMMENT ON DATABASE %I IS %L;', datname, shobj_description(oid, 'pg_database'))
FROM pg_database WHERE datname = current_database() AND shobj_description(oid, 'pg_database') IS NOT NULL;
SQL
}

etape_base() {
  exiger_base_absente
  local n proprietes enc coll ctype fournisseur proprietaire sha octets arrivee t0 t1
  n="$(sessions_poste)" || echec "base : sessions du poste illisibles, code $?"
  [[ $n == 0 ]] || echec "base : $n autres sessions ouvertes sur $BASE au poste"
  proprietes="$(psql_poste verif_lecture <<<"SELECT concat_ws(' ', pg_encoding_to_char(encoding), datcollate, datctype, datlocprovider, quote_ident(pg_get_userbyid(datdba)), pg_database_size(datname)) FROM pg_database WHERE datname = current_database();")"
  read -r enc coll ctype fournisseur proprietaire octets <<<"$proprietes"
  [[ $fournisseur == c ]] || echec "base : fournisseur de locale $fournisseur ; seul libc est prévu"
  exiger_place $((octets * 2)) "dump et base"
  sql_niveau_base >"$TRAVAIL/niveau_base.sql"
  journal "base : au poste $enc, $coll, $ctype, libc, propriétaire $proprietaire, $octets octets"
  journal "base : niveau de la base, à reposer après la restauration ($(wc -l <"$TRAVAIL/niveau_base.sql") instructions) :"
  sed 's/^/    /' "$TRAVAIL/niveau_base.sql"

  t0="$(date +%s)"
  PGOPTIONS='-c default_transaction_read_only=on' pg_dump -w -h localhost -p 5432 -U postgres -Fc "$BASE" |
    compter "$TRAVAIL/dump.empreinte" |
    serveur "mkdir -p ~/$DOSSIER_DUMP && chmod 700 ~/$DOSSIER_DUMP && cat > ~/$DOSSIER_DUMP/$BASE.dump && chmod 600 ~/$DOSSIER_DUMP/$BASE.dump" ||
    echec "base : dump ou transfert, code $?"
  read -r sha octets <"$TRAVAIL/dump.empreinte"
  arrivee="$(serveur "sha256sum < ~/$DOSSIER_DUMP/$BASE.dump | cut -d' ' -f1; stat -c %s ~/$DOSSIER_DUMP/$BASE.dump" | tr '\n' ' ')"
  [[ $arrivee == "$sha $octets " ]] || echec "base : dump à l'arrivée ($arrivee) différent du départ ($sha $octets)"
  fait "dump : $octets octets, SHA-256 $sha, calculé en route et relu à l'arrivée : identique ; $(($(date +%s) - t0)) s"

  serveur "createdb -w -h localhost -p 5432 -U postgres -T template0 -E $enc --lc-collate=$coll --lc-ctype=$ctype --locale-provider=libc -O $proprietaire $BASE" ||
    echec "base : createdb, code $?"
  fait "base $BASE créée depuis template0 ($enc, $coll, $ctype, libc, propriétaire $proprietaire)"
  t1="$(date +%s)"
  serveur "pg_restore -w -h localhost -p 5432 -U postgres -d $BASE --exit-on-error -j 4 ~/$DOSSIER_DUMP/$BASE.dump 2>~/$DOSSIER_DUMP/restauration.err" ||
    echec "base : pg_restore arrêté à la première erreur, code $? (sortie d'erreur gardée au serveur, non affichée)"
  fait "pg_restore --exit-on-error -j 4 : $(($(date +%s) - t1)) s"
  t1="$(date +%s)"
  psql_serveur postgres "$BASE" ecriture <<<"ANALYZE;" || echec "base : ANALYZE, code $?"
  fait "ANALYZE : $(($(date +%s) - t1)) s"
  psql_serveur postgres "$BASE" ecriture <"$TRAVAIL/niveau_base.sql" || echec "base : niveau de la base, code $?"
  fait "niveau de la base reposé ; durée totale $(($(date +%s) - t0)) s"
}

# --- fichiers -----------------------------------------------------------------------

# sha_sans_adaptation <chemin> : l'empreinte d'un fichier d'environnement, sans les
# lignes que `adapter` pose ; grep termine chaque ligne, la dernière comprise.
sha_sans_adaptation() {
  { grep -vE '^[[:space:]]*(export[[:space:]]+)?(HOTE_UID|HOTE_GID)=' "$1" || true; } | sha256sum | cut -d' ' -f1
}

# copier <chemin relatif> <secret|public> : poste → serveur, mode conservé ; jamais
# réécrit s'il est déjà au serveur et différent.
copier() {
  local f=$1 nature=$2 mode local_sha distant fond
  mode="$(stat -c %a "$SOURCE/$f")"
  local_sha="$(sha256sum <"$SOURCE/$f" | cut -d' ' -f1)"
  distant="$(serveur "if [ -e $CLONE_SERVEUR/$f ]; then sha256sum < $CLONE_SERVEUR/$f | cut -d' ' -f1; fi" 2>/dev/null)" ||
    echec "fichiers : $f, code $?"
  if [[ -n $distant ]]; then
    if [[ $distant != "$local_sha" ]]; then
      [[ " ${FICHIERS_ENV[*]} " == *" $f "* ]] || echec "fichiers : $f présent au serveur et différent ; il n'est pas réécrit"
      fond="$(serveur "$(declare -f sha_sans_adaptation); sha_sans_adaptation $CLONE_SERVEUR/$f" 2>/dev/null)" || echec "fichiers : $f, code $?"
      [[ $fond == "$(sha_sans_adaptation "$SOURCE/$f")" ]] ||
        echec "fichiers : $f présent au serveur et différent (hors adaptation) ; il n'est pas réécrit"
    fi
    deja "$f"
  else
    serveur "umask 077 && mkdir -p $(dirname "$CLONE_SERVEUR/$f") && cat > $CLONE_SERVEUR/$f.transfert && chmod $mode $CLONE_SERVEUR/$f.transfert && mv $CLONE_SERVEUR/$f.transfert $CLONE_SERVEUR/$f" \
      <"$SOURCE/$f" 2>/dev/null || echec "fichiers : $f, code $?"
    distant="$(serveur "sha256sum < $CLONE_SERVEUR/$f | cut -d' ' -f1" 2>/dev/null)" || echec "fichiers : $f, code $?"
    [[ $distant == "$local_sha" ]] || echec "fichiers : $f différent à l'arrivée"
    fait "$f copié"
  fi
  distant="$(serveur "stat -c '%a %U' $CLONE_SERVEUR/$f")"
  [[ ${distant% *} == "$mode" ]] || echec "fichiers : $f en mode ${distant% *} au serveur, $mode au poste"
  if [[ $nature == secret ]]; then
    journal "fichiers : $f — $(stat -c %s "$SOURCE/$f") octets — mode $distant — empreinte égale au poste (hors adaptation)"
  else
    journal "fichiers : $f — $(stat -c %s "$SOURCE/$f") octets — mode $distant — SHA-256 $local_sha"
  fi
}

etape_fichiers() {
  exiger_fichiers_source
  local f mode
  mode="$(stat -c %a "$SOURCE/$DOSSIER_SECRETS")"
  serveur "mkdir -p $CLONE_SERVEUR/$DOSSIER_SECRETS && chmod $mode $CLONE_SERVEUR/$DOSSIER_SECRETS" ||
    echec "fichiers : $DOSSIER_SECRETS, code $?"
  journal "fichiers : $DOSSIER_SECRETS/ — mode $(serveur "stat -c '%a %U' $CLONE_SERVEUR/$DOSSIER_SECRETS")"
  for f in "${FICHIERS_ENV[@]}" "${FICHIERS_SECRETS[@]}"; do
    copier "$f" secret
  done
}

# --- adapter ------------------------------------------------------------------------

# Au serveur : la valeur de HOTE_UID et HOTE_GID, par leur nom, dans chaque fichier
# d'environnement qui les porte ; ajoutées au premier si aucun ne les porte. Refus si une
# valeur cite encore le dossier personnel du poste (le nom seul est affiché).
programme_adapter() {
  cat <<FIN
set -euo pipefail
cd ~/$CLONE_SERVEUR
fichiers=(${FICHIERS_ENV[*]})
poste=\$(grep -lE '/home/$(id -un)(/|\$)' "\${fichiers[@]}" || true)
if [ -n "\$poste" ]; then
  for f in \$poste; do echo "  \$f : \$(grep -E '/home/$(id -un)(/|\$)' "\$f" | cut -d= -f1 | tr '\n' ' ')"; done
  exit 3
fi
for paire in HOTE_UID=$UID_SERVEUR HOTE_GID=$GID_SERVEUR; do
  nom=\${paire%%=*}
  trouve=0
  for f in "\${fichiers[@]}"; do
    if grep -qE "^[[:space:]]*(export[[:space:]]+)?\$nom=" "\$f"; then
      trouve=1
      if [ "\$(grep -cE "^[[:space:]]*(export[[:space:]]+)?\$nom=" "\$f")" = 1 ] && grep -qxF "\$paire" "\$f"; then
        echo "déjà : \$paire dans \$f"
      else
        sed -i -E "s/^[[:space:]]*(export[[:space:]]+)?\$nom=.*/\$paire/" "\$f"
        echo "fait : \$paire dans \$f"
      fi
    fi
  done
  if [ \$trouve = 0 ]; then
    f=\${fichiers[0]}
    [ -z "\$(tail -c1 "\$f")" ] || printf '\n' >>"\$f"
    printf '%s\n' "\$paire" >>"\$f"
    echo "fait : \$paire ajoutée à \$f"
  fi
done
FIN
}

etape_adapter() {
  local sortie code=0
  sortie="$(programme_adapter | serveur 'bash -s' 2>/dev/null)" || code=$?
  if [[ $code -eq 3 ]]; then
    printf '%s\n' "$sortie"
    echec "adapter : des variables citent le dossier personnel du poste (noms ci-dessus) ; à soumettre"
  fi
  [[ $code -eq 0 ]] || echec "adapter : code $code"
  printf '%s\n' "$sortie" | while IFS= read -r ligne; do journal "adapter : $ligne"; done
}

# --- modele -------------------------------------------------------------------------

valeur_config() {
  grep -E "^$1=" "$DEPOT/$CONFIG_MODELE" | head -1 | cut -d= -f2-
}

# programme_inventaire_modele <racine du cache> <modèle> <révision> : le programme qui
# rend chemin relatif, taille et SHA-256 de chaque fichier de la révision, liens suivis,
# triés (au serveur, la racine est « $HOME/… », développée par le bash distant).
programme_inventaire_modele() {
  cat <<FIN
set -euo pipefail
cd "$1/models--${2//\//--}/snapshots/$3"
find . \( -type l -o -type f \) | LC_ALL=C sort | while IFS= read -r f; do
  printf '%s\t%s\t%s\n' "\$f" "\$(stat -L -c %s "\$f")" "\$(sha256sum < "\$f" | cut -d' ' -f1)"
done
FIN
}

etape_modele() {
  local modele revision dossier cache="$HOME/.cache/huggingface/hub" blobs octets t0
  modele="$(valeur_config MODEL_ID)"
  revision="$(valeur_config REVISION)"
  [[ $modele =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ && $revision =~ ^[0-9a-f]{40}$ ]] ||
    echec "modele : MODEL_ID ou REVISION illisible dans $CONFIG_MODELE"
  dossier="models--${modele//\//--}"
  [[ -d $cache/$dossier/snapshots/$revision ]] || echec "modele : révision $revision absente du cache du poste"
  programme_inventaire_modele "$cache" "$modele" "$revision" | bash -s >"$TRAVAIL/modele.poste"
  octets="$(awk -F'\t' '{ s += $2 } END { print s }' "$TRAVAIL/modele.poste")"
  journal "modele : $modele, révision $revision — poste : $(wc -l <"$TRAVAIL/modele.poste") fichiers, $octets octets"
  programme_inventaire_modele "\$HOME/$CACHE_SERVEUR" "$modele" "$revision" | serveur 'bash -s' >"$TRAVAIL/modele.serveur" 2>/dev/null || true
  if cmp -s "$TRAVAIL/modele.poste" "$TRAVAIL/modele.serveur"; then
    deja "révision $revision au serveur, fichiers et empreintes égaux"
  else
    exiger_place "$octets" "cache du modèle"
    mapfile -t blobs < <(find "$cache/$dossier/snapshots/$revision" -type l -printf '%l\n' | sed 's#.*/##' | LC_ALL=C sort -u)
    local -a envoi=("${blobs[@]/#/$dossier/blobs/}" "$dossier/snapshots/$revision")
    [[ ! -f $cache/$dossier/refs/$revision ]] || envoi+=("$dossier/refs/$revision")
    t0="$(date +%s)"
    (cd "$cache" && tar -cf - "${envoi[@]}") |
      serveur "mkdir -p ~/$CACHE_SERVEUR && tar -C ~/$CACHE_SERVEUR -xpf -" || echec "modele : transfert, code $?"
    fait "révision $revision transférée : ${#blobs[@]} fichiers de données, $(($(date +%s) - t0)) s"
    programme_inventaire_modele "\$HOME/$CACHE_SERVEUR" "$modele" "$revision" | serveur 'bash -s' >"$TRAVAIL/modele.serveur"
  fi
  cmp -s "$TRAVAIL/modele.poste" "$TRAVAIL/modele.serveur" || echec "modele : fichiers ou empreintes différents au serveur"
  journal "modele : serveur — $(wc -l <"$TRAVAIL/modele.serveur") fichiers, empreintes égales au poste ; inventaire $(sha256sum <"$TRAVAIL/modele.poste" | cut -d' ' -f1)"
}

# --- sonde --------------------------------------------------------------------------

etape_sonde() {
  local dossier mode etat
  dossier="$(dirname "$JOURNAL_SONDE")"
  [[ -f $SOURCE/$JOURNAL_SONDE ]] || echec "sonde : $JOURNAL_SONDE absent au poste (son mode fait celui du serveur)"
  mode="$(stat -c %a "$SOURCE/$dossier")"
  serveur "[ -d $CLONE_SERVEUR/$dossier ] || { mkdir -p $CLONE_SERVEUR/$dossier && chmod $mode $CLONE_SERVEUR/$dossier; }"
  copier "$ECHANTILLON" public
  mode="$(stat -c %a "$SOURCE/$JOURNAL_SONDE")"
  etat="$(serveur "if [ -d $CLONE_SERVEUR/$JOURNAL_SONDE ]; then echo dossier; elif [ -f $CLONE_SERVEUR/$JOURNAL_SONDE ]; then echo fichier; else echo absent; fi")"
  case $etat in
    dossier) echec "sonde : $JOURNAL_SONDE est un dossier au serveur ; un fichier est attendu" ;;
    fichier) deja "$JOURNAL_SONDE (fichier)" ;;
    absent)
      serveur "install -m $mode /dev/null $CLONE_SERVEUR/$JOURNAL_SONDE"
      fait "$JOURNAL_SONDE créé vide (décision de Max)"
      ;;
  esac
  journal "sonde : $JOURNAL_SONDE — $(serveur "stat -c '%F, %s octets, mode %a %U' $CLONE_SERVEUR/$JOURNAL_SONDE")"
}

# --- preuve -------------------------------------------------------------------------

DIFFERENTS=()

# comparer <libellé> <poste> <serveur> [secret] : deux fichiers de lignes.
comparer() {
  if cmp -s "$2" "$3"; then
    journal "preuve : $1 — identique ($(wc -l <"$2") lignes)"
  else
    DIFFERENTS+=("$1")
    journal "preuve : $1 — DIFFÉRENT"
    [[ ${4:-} == secret ]] || diff "$2" "$3" | head -40 | sed 's/^/    /'
  fi
}

# releve <rôle> <nom> : le SQL de l'entrée standard, joué des deux côtés, en lecture seule.
releve() {
  local sql
  sql="$(cat)"
  lecture poste "$1" <<<"$sql" >"$TRAVAIL/$2.poste"
  lecture serveur "$1" <<<"$sql" >"$TRAVAIL/$2.serveur"
}

SQL_LIGNES="SELECT format('SELECT %L || chr(9) || count(*) FROM %I.%I', n.nspname || '.' || c.relname, n.nspname, c.relname)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p') AND n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND n.nspname NOT LIKE 'pg_toast%' ORDER BY 1 \\gexec"

SQL_SEQUENCES="SELECT format('SELECT %L || chr(9) || last_value || chr(9) || is_called FROM %I.%I',
  n.nspname || '.' || c.relname, n.nspname, c.relname)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'S' ORDER BY 1 \\gexec"

normaliser_schema() {
  grep -vE '^--' | grep -vE '^\\(restrict|unrestrict) ' |
    grep -vE '^(SET |SELECT pg_catalog\.set_config)' | grep -vE '^[[:space:]]*$'
}

# connexion <rôle> <fichier> : le rôle se connecte à la base par TCP sur 127.0.0.1 avec
# ce fichier de mots de passe ; l'hôte de la ligne du fichier est cherché parmi ceux des
# Compose et de livrer. Ne rend que « connecté <hôte> », « refusé » ou « aucune entrée ».
programme_connexion() {
  cat <<FIN
set -uo pipefail
cd ~/$CLONE_SERVEUR
fichier="$2"
[ "\$fichier" = "~/.pgpass" ] && fichier=\$HOME/.pgpass
erreurs=\$(mktemp)
trap 'rm -f "\$erreurs"' EXIT
for h in host.docker.internal localhost 127.0.0.1 172.17.0.1; do
  lu=\$(PGPASSFILE="\$fichier" PGCONNECT_TIMEOUT=5 psql -w -X -q -A -t \
    "host=\$h hostaddr=127.0.0.1 port=5432 dbname=$BASE user=$1" -c 'SELECT current_user' 2>"\$erreurs")
  if [ \$? -eq 0 ] && [ "\$lu" = "$1" ]; then echo "connecté \$h"; exit 0; fi
  grep -qiE 'no password supplied|aucun mot de passe' "\$erreurs" || { echo "refusé"; exit 1; }
done
echo "aucune entrée"
exit 1
FIN
}

etape_preuve() {
  local l role fichier resultat code ligne
  l="$(liste_sql)"
  DIFFERENTS=()

  # 1. Empreintes du corpus, et la base du poste inchangée (ajout C).
  contre_reference serveur || DIFFERENTS+=("empreintes du serveur")
  contre_reference poste || DIFFERENTS+=("empreintes du poste après le transfert")

  # 2. Lignes, par count(*) (ajout A) ; séquences (ajout B).
  releve postgres lignes <<<"$SQL_LIGNES"
  comparer "lignes par table, count(*)" "$TRAVAIL/lignes.poste" "$TRAVAIL/lignes.serveur"
  releve postgres sequences <<<"$SQL_SEQUENCES"
  comparer "séquences (last_value, is_called)" "$TRAVAIL/sequences.poste" "$TRAVAIL/sequences.serveur"

  # 3. Schéma : pg_dump --schema-only, propriétaires et droits compris.
  PGOPTIONS='-c default_transaction_read_only=on' pg_dump -w -h localhost -p 5432 -U postgres --schema-only "$BASE" |
    normaliser_schema >"$TRAVAIL/schema.poste" || echec "preuve : schéma du poste, code $?"
  serveur "PGOPTIONS='-c default_transaction_read_only=on' pg_dump -w -h localhost -p 5432 -U postgres --schema-only $BASE" |
    normaliser_schema >"$TRAVAIL/schema.serveur" || echec "preuve : schéma du serveur, code $?"
  comparer "schéma (pg_dump --schema-only, propriétaires et droits)" "$TRAVAIL/schema.poste" "$TRAVAIL/schema.serveur"
  journal "preuve : schéma — poste $(sha256sum <"$TRAVAIL/schema.poste" | cut -d' ' -f1) — serveur $(sha256sum <"$TRAVAIL/schema.serveur" | cut -d' ' -f1)"

  # 4. Extensions.
  releve verif_lecture extensions <<<"SELECT concat_ws(' ', extname, extversion, extnamespace::regnamespace) FROM pg_extension ORDER BY 1;"
  comparer "extensions" "$TRAVAIL/extensions.poste" "$TRAVAIL/extensions.serveur"
  journal "preuve : extensions — $(tr '\n' ';' <"$TRAVAIL/extensions.serveur")"

  # 5. Migrations.
  releve verif_lecture migrations <<<"$SQL_MIGRATIONS"
  comparer "migrations (nombre, versions et sommes)" "$TRAVAIL/migrations.poste" "$TRAVAIL/migrations.serveur"
  journal "preuve : migrations — $(cut -f3 "$TRAVAIL/migrations.serveur") appliquées"

  # 6. Rôles : attributs, empreinte du mot de passe (comparée, jamais affichée),
  # appartenances, réglages ; niveau de la base.
  releve postgres roles <<<"SELECT concat_ws(E'\t', rolname, rolsuper, rolinherit, rolcreaterole, rolcreatedb, rolcanlogin, rolreplication, rolbypassrls, rolconnlimit, coalesce(rolvaliduntil::text, '-'), md5(coalesce(rolpassword, ''))) FROM pg_authid WHERE rolname IN ($l) ORDER BY rolname;" 2>/dev/null
  comparer "rôles : attributs et mots de passe" "$TRAVAIL/roles.poste" "$TRAVAIL/roles.serveur" secret
  while IFS=$'\t' read -r role ligne; do
    resultat=différent
    grep -qxF "$role"$'\t'"$ligne" "$TRAVAIL/roles.serveur" && resultat=identique
    journal "preuve : rôle $role — $(cut -f1-9 <<<"$ligne" | tr '\t' ' ') — mot de passe et attributs : $resultat"
  done <"$TRAVAIL/roles.poste"
  releve verif_lecture appartenances <<<"SELECT concat_ws(' ', r.rolname, m.rolname, g.rolname, a.admin_option, a.inherit_option, a.set_option) FROM pg_auth_members a JOIN pg_roles r ON r.oid = a.roleid JOIN pg_roles m ON m.oid = a.member JOIN pg_roles g ON g.oid = a.grantor WHERE r.rolname IN ($l) OR m.rolname IN ($l) ORDER BY 1;"
  comparer "appartenances" "$TRAVAIL/appartenances.poste" "$TRAVAIL/appartenances.serveur"
  releve verif_lecture reglages_roles <<<"SELECT concat_ws(' ', r.rolname, s.setconfig::text) FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole WHERE s.setdatabase = 0 AND r.rolname IN ($l) ORDER BY 1;"
  comparer "réglages des rôles" "$TRAVAIL/reglages_roles.poste" "$TRAVAIL/reglages_roles.serveur"
  releve verif_lecture niveau_base <<<"SELECT concat_ws(E'\t', pg_get_userbyid(d.datdba), coalesce(d.datacl::text, '-'), d.datconnlimit, d.datallowconn, coalesce(shobj_description(d.oid, 'pg_database'), '-'), (SELECT coalesce(string_agg(coalesce(r.rolname, '*') || ' ' || s.setconfig::text, ' ; ' ORDER BY coalesce(r.rolname, '*')), '-') FROM pg_db_role_setting s LEFT JOIN pg_roles r ON r.oid = s.setrole WHERE s.setdatabase = d.oid)) FROM pg_database d WHERE d.datname = current_database();"
  comparer "niveau de la base (propriétaire, datacl, limite, connexions admises, commentaire, réglages)" "$TRAVAIL/niveau_base.poste" "$TRAVAIL/niveau_base.serveur"
  journal "preuve : niveau de la base — $(tr '\t' ' ' <"$TRAVAIL/niveau_base.serveur")"
  for ligne in "${CONNEXIONS[@]}"; do
    read -r role fichier <<<"$ligne"
    code=0
    resultat="$(programme_connexion "$role" "$fichier" | serveur 'bash -s' 2>/dev/null)" || code=$?
    if [[ $code -eq 0 && $resultat == connecté* ]]; then
      journal "preuve : connexion de $role avec $fichier (TCP, 127.0.0.1) — $resultat"
    else
      DIFFERENTS+=("connexion de $role avec $fichier")
      journal "preuve : connexion de $role avec $fichier — ${resultat:-code $code}"
    fi
  done

  # 7. Comptes et critiques.
  releve postgres comptes <<<"SELECT 'comptes ' || (SELECT count(*) FROM application.comptes) || ' ; critiques ' || (SELECT count(*) FROM application.critiques);"
  comparer "comptes et critiques" "$TRAVAIL/comptes.poste" "$TRAVAIL/comptes.serveur"
  journal "preuve : $(cat "$TRAVAIL/comptes.serveur")"

  # 8. Paramètres de la base.
  releve postgres parametres <<<"SELECT concat_ws(' ', pg_encoding_to_char(encoding), datcollate, datctype, datlocprovider, current_setting('TimeZone')) FROM pg_database WHERE datname = current_database();"
  comparer "paramètres (encodage, classement, fournisseur, TimeZone)" "$TRAVAIL/parametres.poste" "$TRAVAIL/parametres.serveur"
  journal "preuve : paramètres — $(cat "$TRAVAIL/parametres.serveur")"

  if ((${#DIFFERENTS[@]} > 0)); then
    echec "preuve : ${#DIFFERENTS[@]} contrôles différents : ${DIFFERENTS[*]}"
  fi
  journal "preuve : tous les contrôles identiques"
}

# --- nettoyer -----------------------------------------------------------------------

etape_nettoyer() {
  serveur "rm -f ~/$DOSSIER_DUMP/$BASE.dump ~/$DOSSIER_DUMP/restauration.err && { [ ! -d ~/$DOSSIER_DUMP ] || rmdir ~/$DOSSIER_DUMP; }"
  [[ -z $(serveur "ls -A ~/$DOSSIER_DUMP 2>/dev/null || true") ]] || echec "nettoyer : ~/$DOSSIER_DUMP n'est pas vide"
  fait "dump supprimé du serveur ; ~/$DOSSIER_DUMP retiré"
  journal "serveur : $(place_serveur) octets libres"
}

# --- journaux et clone : après chaque livraison au serveur --------------------------

# Les écarts du clone du serveur, relus au poste : chaque journal non suivi (directement
# sous le dossier des journaux) dans $TRAVAIL/journaux, l'index modifié dans
# INDEX_MODIFIE. Tout autre écart arrête : rien n'est copié ni retiré.
INDEX_MODIFIE=0
ecarts_du_clone() {
  local etape=$1 ligne chemin
  serveur "cd $CLONE_SERVEUR && git status --porcelain --untracked-files=all" >"$TRAVAIL/ecarts" ||
    echec "$etape : état du clone du serveur illisible, code $?"
  : >"$TRAVAIL/journaux"
  INDEX_MODIFIE=0
  while IFS= read -r ligne; do
    chemin=${ligne:3}
    case $ligne in
      " M $INDEX_JOURNAL") INDEX_MODIFIE=1 ;;
      "?? $DOSSIER_JOURNAL/"*)
        [[ ${chemin#"$DOSSIER_JOURNAL/"} =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] ||
          echec "$etape : nom de journal refusé au serveur : $chemin"
        printf '%s\n' "$chemin" >>"$TRAVAIL/journaux"
        ;;
      *) echec "$etape : écart du clone du serveur hors des journaux : $ligne — rien n'est copié ni retiré" ;;
    esac
  done <"$TRAVAIL/ecarts"
}

# Les lignes ajoutées à l'index du serveur depuis son commit, dans $TRAVAIL/index.ajouts ;
# une ligne retirée ou changée arrête.
lignes_ajoutees_index() {
  local etape=$1
  serveur "cd $CLONE_SERVEUR && git diff --no-color --no-ext-diff -U0 HEAD -- $INDEX_JOURNAL" >"$TRAVAIL/index.diff" ||
    echec "$etape : différence de l'index illisible, code $?"
  awk -v ajouts="$TRAVAIL/index.ajouts" -v retraits="$TRAVAIL/index.retraits" '
    /^@@/ { h = 1; next }
    h && /^\+/ { print substr($0, 2) >ajouts; next }
    h && /^-/ { print substr($0, 2) >retraits }
  ' "$TRAVAIL/index.diff"
  touch "$TRAVAIL/index.ajouts" "$TRAVAIL/index.retraits"
  [[ ! -s $TRAVAIL/index.retraits ]] ||
    echec "$etape : l'index du serveur a perdu ou changé $(wc -l <"$TRAVAIL/index.retraits") ligne(s) — rien n'est copié ni retiré"
}

# sha_serveur <chemin relatif au clone> : l'empreinte d'un fichier du clone du serveur.
sha_serveur() {
  serveur "sha256sum < $CLONE_SERVEUR/$1 | cut -d' ' -f1"
}

etape_journaux() {
  local chemin distant cible arrivee ligne n=0
  ecarts_du_clone journaux
  while IFS= read -r chemin; do
    n=$((n + 1))
    distant="$(sha_serveur "$chemin")" || echec "journaux : $chemin, code $?"
    cible="$DEPOT/$chemin"
    if [[ -e $cible ]]; then
      [[ $(sha256sum <"$cible" | cut -d' ' -f1) == "$distant" ]] ||
        echec "journaux : $chemin présent au poste et différent ; il n'est pas réécrit"
      deja "$chemin — SHA-256 $distant, égale au poste"
      continue
    fi
    serveur "cat $CLONE_SERVEUR/$chemin" >"$cible.transfert" || echec "journaux : $chemin, code $?"
    arrivee="$(sha256sum <"$cible.transfert" | cut -d' ' -f1)"
    if [[ $arrivee != "$distant" ]]; then
      rm -f "$cible.transfert"
      echec "journaux : $chemin différent à l'arrivée"
    fi
    chmod 644 "$cible.transfert"
    mv "$cible.transfert" "$cible"
    fait "$chemin copié — SHA-256 $distant, égale des deux côtés"
  done <"$TRAVAIL/journaux"
  if [[ $INDEX_MODIFIE == 1 ]]; then
    lignes_ajoutees_index journaux
    while IFS= read -r ligne; do
      if grep -qxF -- "$ligne" "$DEPOT/$INDEX_JOURNAL"; then
        deja "index : une ligne du serveur, déjà au poste"
      else
        [[ -z $(tail -c1 "$DEPOT/$INDEX_JOURNAL") ]] || printf '\n' >>"$DEPOT/$INDEX_JOURNAL"
        printf '%s\n' "$ligne" >>"$DEPOT/$INDEX_JOURNAL"
        fait "index : une ligne du serveur ajoutée au poste"
      fi
    done <"$TRAVAIL/index.ajouts"
  fi
  journal "journaux : $n journal(aux) du serveur, chacun au poste à la même empreinte ; à commiter, puis l'étiquette, puis l'étape clone"
}

# clone : le clone du serveur remis au propre, puis avancé à l'étiquette. Seulement si
# chaque journal du serveur est au poste ET dans l'étiquette, à la même empreinte, et
# chaque ligne ajoutée à l'index du serveur dans l'index de l'étiquette.
etape_clone() {
  local tag=$ETIQUETTE_CLONE chemin distant dans_tag au_poste ligne commit tete n=0
  [[ -n $tag ]] || echec "clone : TRANSFERT_ETIQUETTE n'est pas donnée"
  [[ $tag =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || echec "clone : étiquette refusée : $tag"
  serveur "cd $CLONE_SERVEUR && git fetch --quiet --tags origin" || echec "clone : git fetch au serveur, code $?"
  [[ $(serveur "cd $CLONE_SERVEUR && git cat-file -t refs/tags/$tag 2>/dev/null || :") == tag ]] ||
    echec "clone : $tag absente du clone du serveur, ou légère"
  ecarts_du_clone clone
  # Les preuves, toutes, avant de retirer quoi que ce soit.
  while IFS= read -r chemin; do
    n=$((n + 1))
    distant="$(sha_serveur "$chemin")" || echec "clone : $chemin, code $?"
    au_poste=""
    [[ -e $DEPOT/$chemin ]] && au_poste="$(sha256sum <"$DEPOT/$chemin" | cut -d' ' -f1)"
    [[ $au_poste == "$distant" ]] ||
      echec "clone : $chemin n'est pas au poste à la même empreinte — jouez l'étape journaux d'abord ; rien n'est retiré"
    dans_tag="$(serveur "cd $CLONE_SERVEUR && { git cat-file -e refs/tags/$tag:$chemin 2>/dev/null && git show refs/tags/$tag:$chemin | sha256sum | cut -d' ' -f1; } || :")"
    [[ $dans_tag == "$distant" ]] ||
      echec "clone : $chemin absent de $tag ou différent — commitez les journaux et posez l'étiquette d'abord ; rien n'est retiré"
  done <"$TRAVAIL/journaux"
  if [[ $INDEX_MODIFIE == 1 ]]; then
    lignes_ajoutees_index clone
    serveur "cd $CLONE_SERVEUR && git show refs/tags/$tag:$INDEX_JOURNAL" >"$TRAVAIL/index.etiquette" ||
      echec "clone : index de $tag illisible, code $?"
    while IFS= read -r ligne; do
      grep -qxF -- "$ligne" "$TRAVAIL/index.etiquette" ||
        echec "clone : une ligne de l'index du serveur manque à $tag — rien n'est retiré"
    done <"$TRAVAIL/index.ajouts"
  fi
  journal "clone : $n journal(aux) du serveur, chacun au poste et dans $tag à la même empreinte"
  # Alors seulement.
  while IFS= read -r chemin; do
    serveur "rm -f $CLONE_SERVEUR/$chemin" || echec "clone : $chemin, code $?"
  done <"$TRAVAIL/journaux"
  if [[ $INDEX_MODIFIE == 1 ]]; then
    serveur "cd $CLONE_SERVEUR && git checkout --quiet HEAD -- $INDEX_JOURNAL" || echec "clone : index, code $?"
  fi
  serveur "cd $CLONE_SERVEUR && git merge --quiet --ff-only refs/tags/$tag" ||
    echec "clone : avance rapide impossible jusqu'à $tag, code $?"
  [[ -z $(serveur "cd $CLONE_SERVEUR && git status --porcelain --untracked-files=all") ]] ||
    echec "clone : le clone du serveur n'est pas propre après l'avance"
  commit="$(serveur "cd $CLONE_SERVEUR && git rev-parse refs/tags/$tag^{commit}")"
  tete="$(serveur "cd $CLONE_SERVEUR && git rev-parse HEAD")"
  [[ -n $commit && $commit == "$tete" ]] || echec "clone : HEAD du serveur n'est pas $tag"
  fait "clone du serveur propre, à $tag (${commit:0:12})"
}

# --- Principal ----------------------------------------------------------------------

ETAPES=(verifier temoin images publiques pgpass roles base fichiers adapter modele sonde preuve nettoyer journaux clone)

principal() {
  (($# > 0)) || { echo "usage : transferer.sh <étape>… (${ETAPES[*]})" >&2; exit 2; }
  local e
  for e in "$@"; do
    [[ " ${ETAPES[*]} " == *" $e "* ]] || { echo "étape inconnue : $e (${ETAPES[*]})" >&2; exit 2; }
  done
  preparer
  trap finir EXIT
  journal "transfert — $(hostname) → $HOTE — script $(sha256sum <"${BASH_SOURCE[0]}" | cut -d' ' -f1) — étapes : $*"
  for e in "$@"; do
    journal "— étape $e"
    "etape_$e"
  done
  journal "fin : $*"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  principal "$@"
fi
