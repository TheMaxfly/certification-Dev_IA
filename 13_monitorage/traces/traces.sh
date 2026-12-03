#!/usr/bin/env bash
# Les traces par requête : Langfuse, projet Compose `traces`, interface sur 127.0.0.1:3100.
#
#   make traces          génère les secrets s'ils manquent, lève Langfuse, attend l'interface
#   make traces-etat     dit ce qui répond, et la mémoire de chaque conteneur
#   make traces-arret    arrête ; les volumes restent
#   make traces-effacer  supprime les volumes, après une confirmation tapée au clavier
#
# Usage direct : traces.sh secrets | etat | lancer|arreter|effacer <commande compose…>
#                traces.sh essai [--sans-relecture]   la trace d'essai, au contenu inventé
#                traces.sh avec-traces <commande…>    la commande, traces allumées pour elle
# (la commande Compose est celle du Makefile, TRACES_COMPOSE).
#
# avec-traces : l'interrupteur et la paire de clés passent par le processus, jamais par
# un fichier — le .env de l'API sert aussi à la production, où les traces ne sont jamais
# allumées. La commande reçoit API_MODELE_TRACES=1, LANGFUSE_BASE_URL (l'adresse locale)
# et la paire de clés du projet sous les noms du client ; rien d'autre du .env des traces.
#
# Les secrets sont écrits dans le .env de ce dossier (ignoré par git, mode 600), une fois :
# jamais affichés, jamais passés en argument d'un programme (printf est interne au shell),
# jamais écrasés — les volumes en dépendent ; un .env existant est ramené au mode 600. Sans
# .env (perdu, autre clone), l'arrêt et l'effacement désignent le projet par son seul nom.
# Pour les essais : TRACES_ENV désigne un autre fichier, TRACES_DOCKER un autre programme.

set -u

DOSSIER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV="${TRACES_ENV:-$DOSSIER/.env}"
DOCKER="${TRACES_DOCKER:-docker}"
PROJET=traces
INTERFACE=http://127.0.0.1:3100
SANTE="$INTERFACE/api/public/health"
CONFIRMATION="effacer les traces"
# Le client Python de l'essai, à la version relevée à l'installation (serveur 4.90.0 ; le
# client 5.x demande 4.59.0 au moins).
CLIENT_PYTHON=5.2.0

repond() {  # repond <adresse> : 0 si l'adresse rend un statut 200
  [ "$(curl -s -o /dev/null -m 5 -w '%{http_code}' "$1")" = 200 ]
}

memoire_mo() { free -m | awk '/^Mem:/ {print $7}'; }

attendre() {  # attendre <adresse> <secondes>
  local fin=$((SECONDS + $2))
  until repond "$1"; do
    [ "$SECONDS" -ge "$fin" ] && return 1
    sleep 2
  done
}

aleatoire() { openssl rand -hex "$1"; }  # <octets> → 2 × octets caractères hexadécimaux
identifiant() { cat /proc/sys/kernel/random/uuid; }

secrets() {  # le .env des traces, s'il manque
  if [ -e "$ENV" ]; then
    if [ "$(stat -c %a "$ENV")" != 600 ]; then
      chmod 600 "$ENV" || return 1
      echo "Secrets des traces : $ENV ramené au mode 600."
    fi
    echo "Secrets des traces : $ENV existe, gardé tel quel."
    return 0
  fi
  command -v openssl >/dev/null || { echo "openssl manque : secrets non générés." >&2; return 1; }
  [ -r /proc/sys/kernel/random/uuid ] || { echo "Générateur d'identifiants absent." >&2; return 1; }
  (
    umask 077
    # Interrompu, rien ne reste : ni secret à demi écrit, ni fichier hors de l'ignore.
    trap 'rm -f "$ENV.partiel"' EXIT
    trap 'exit 130' INT TERM
    {
      echo "# Secrets des traces (Langfuse), générés le $(date -u +%FT%TZ) par traces.sh."
      echo "# Hors dépôt, mode 600, jamais affichés. Les volumes en dépendent : ne pas les"
      echo "# régénérer sans effacer les volumes (make traces-effacer)."
      # La paire de clés du projet, dans la forme de Langfuse.
      printf 'LANGFUSE_INIT_PROJECT_PUBLIC_KEY=%s\n' "pk-lf-$(identifiant)"
      printf 'LANGFUSE_INIT_PROJECT_SECRET_KEY=%s\n' "sk-lf-$(identifiant)"
      # Lettres, chiffres et un caractère spécial : la règle des mots de passe de Langfuse.
      printf 'LANGFUSE_INIT_USER_PASSWORD=%s\n' "Lf-$(aleatoire 24)"
      printf 'TRACES_NEXTAUTH_SECRET=%s\n' "$(aleatoire 32)"
      printf 'TRACES_SALT=%s\n' "$(aleatoire 32)"
      # 64 caractères hexadécimaux, la forme exigée.
      printf 'TRACES_ENCRYPTION_KEY=%s\n' "$(aleatoire 32)"
      # Hexadécimal : sans échappement dans l'adresse de la base.
      printf 'TRACES_POSTGRES_MOT_DE_PASSE=%s\n' "$(aleatoire 24)"
      printf 'TRACES_CLICKHOUSE_MOT_DE_PASSE=%s\n' "$(aleatoire 24)"
      printf 'TRACES_REDIS_MOT_DE_PASSE=%s\n' "$(aleatoire 24)"
      printf 'TRACES_MINIO_MOT_DE_PASSE=%s\n' "$(aleatoire 24)"
    } >"$ENV.partiel" && mv "$ENV.partiel" "$ENV"
  ) || { rm -f "$ENV.partiel"; echo "Secrets des traces non générés." >&2; return 1; }
  chmod 600 "$ENV"
  echo "Secrets des traces générés dans $ENV (mode 600), non affichés."
}

conteneurs() { docker ps -q --filter "label=com.docker.compose.project=$PROJET"; }

compose_de() {  # COMPOSE : la commande donnée ; sans le .env, le projet par son seul nom
  if [ -e "$ENV" ]; then
    COMPOSE=("$@")
  else
    echo "Pas de $ENV : le projet $PROJET est désigné par son seul nom." >&2
    COMPOSE=("$DOCKER" compose --project-name "$PROJET")
  fi
}

etat() {
  local rc=0 ids
  if repond "$SANTE"; then
    printf '  %-10s répond         %s\n' Interface "$INTERFACE"
  else
    printf '  %-10s NE RÉPOND PAS  %s\n' Interface "$INTERFACE"
    rc=1
  fi
  ids="$(conteneurs)"
  if [ -n "$ids" ]; then
    docker ps --filter "label=com.docker.compose.project=$PROJET" \
      --format 'table {{.Names}}\t{{.Status}}'
    # shellcheck disable=SC2086  # un identifiant par mot
    docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}' $ids
  else
    echo "  Aucun conteneur du projet $PROJET en marche."
  fi
  echo "  Mémoire disponible : $(memoire_mo) Mo"
  return "$rc"
}

lancer() {
  local debut=$SECONDS
  [ "$#" -gt 0 ] || { echo "lancer : la commande Compose manque." >&2; return 2; }
  secrets || return 1
  echo "Mémoire disponible avant : $(memoire_mo) Mo"
  "$@" up -d --wait --wait-timeout 600 || {
    echo "Le Compose des traces n'a pas démarré." >&2
    return 1
  }
  attendre "$SANTE" 300 || { echo "L'interface ne répond pas sur $SANTE." >&2; return 1; }
  etat || return 1
  cat <<EOF

Traces prêtes en $((SECONDS - debut)) s : $INTERFACE/
  Utilisateur : traces@exemple.invalid ; mot de passe : LANGFUSE_INIT_USER_PASSWORD, dans
  $ENV (à lire sans l'afficher dans un terminal partagé).
  Arrêt : make traces-arret (les volumes restent).
EOF
}

arreter() {
  [ "$#" -gt 0 ] || { echo "arreter : la commande Compose manque." >&2; return 2; }
  compose_de "$@"
  "${COMPOSE[@]}" down
}

effacer() {  # geste de Max : une confirmation tapée au clavier, jamais par un tube
  local reponse
  [ "$#" -gt 0 ] || { echo "effacer : la commande Compose manque." >&2; return 2; }
  if [ ! -t 0 ]; then
    echo "Effacer les traces demande une confirmation tapée au clavier : rien n'est effacé." >&2
    return 1
  fi
  echo "Les volumes du projet $PROJET (bases, objets, traces) seront supprimés, sans retour :"
  docker volume ls -q --filter "label=com.docker.compose.project=$PROJET"
  printf 'Pour confirmer, tapez « %s » : ' "$CONFIRMATION"
  read -r reponse
  if [ "$reponse" != "$CONFIRMATION" ]; then
    echo "Rien n'est effacé." >&2
    return 1
  fi
  compose_de "$@"
  "${COMPOSE[@]}" down --volumes
}

essai() {  # la trace d'essai : les deux clés du projet, exportées vers le seul script
  [ -r "$ENV" ] || { echo "Pas de $ENV : lancer d'abord make traces." >&2; return 1; }
  (
    # shellcheck disable=SC1090  # le .env des traces, généré par secrets()
    . "$ENV"
    export LANGFUSE_INIT_PROJECT_PUBLIC_KEY LANGFUSE_INIT_PROJECT_SECRET_KEY
    export LANGFUSE_BASE_URL="$INTERFACE"
    exec uv run --quiet --no-project --with "langfuse==$CLIENT_PYTHON" \
      python -I "$DOSSIER/essai_trace.py" "$@"
  )
}

avec_traces() {  # la commande donnée, traces allumées pour elle seule (sous-shell)
  [ "$#" -gt 0 ] || { echo "avec-traces : la commande manque." >&2; return 2; }
  [ -r "$ENV" ] || { echo "Pas de $ENV : lancer d'abord make traces." >&2; return 1; }
  (
    # shellcheck disable=SC1090  # le .env des traces, généré par secrets()
    . "$ENV"
    if [ -z "${LANGFUSE_INIT_PROJECT_PUBLIC_KEY:-}" ] ||
      [ -z "${LANGFUSE_INIT_PROJECT_SECRET_KEY:-}" ]; then
      echo "avec-traces : la paire de clés du projet manque dans $ENV ; rien n'est lancé." >&2
      exit 1
    fi
    # Aucun nom du .env n'est transmis tel quel, même déjà exporté par l'appelant.
    while IFS='=' read -r nom _; do
      case "$nom" in '' | \#*) ;; *) export -n "$nom" ;; esac
    done <"$ENV"
    export API_MODELE_TRACES=1
    export LANGFUSE_BASE_URL="$INTERFACE"
    export LANGFUSE_PUBLIC_KEY="$LANGFUSE_INIT_PROJECT_PUBLIC_KEY"
    export LANGFUSE_SECRET_KEY="$LANGFUSE_INIT_PROJECT_SECRET_KEY"
    # Posée, elle ferait écrire au client son propre journal (README du module 11).
    unset LANGFUSE_DEBUG
    exec "$@"
  )
}

action="${1:-}"
shift || true
case "$action" in
  secrets) secrets ;;
  etat) etat ;;
  lancer) lancer "$@" ;;
  arreter) arreter "$@" ;;
  effacer) effacer "$@" ;;
  essai) essai "$@" ;;
  avec-traces) avec_traces "$@" ;;
  *)
    echo "Usage : traces.sh secrets|etat|essai|avec-traces|lancer|arreter|effacer <commande…>" >&2
    exit 2
    ;;
esac
