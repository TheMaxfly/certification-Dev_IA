#!/usr/bin/env bash
# Le signal de vie du serveur vers Healthchecks.io (module 15, 0.5.0).
#
#   signal_vie.sh machine              un signal « machine » (minuterie, 5 min)
#   signal_vie.sh application          un signal « application », si elle est saine
#                                      (minuterie, chaque minute)
#   signal_vie.sh demarrage            au démarrage : « application » sort de la pause
#                                      et doit être saine dans le délai de grâce
#   signal_vie.sh pause [application]  à l'arrêt propre : les deux contrôles (ou le seul
#                                      « application ») mis en pause
#
# Installé en /usr/local/lib/senpai/ par `installer_signal_vie.sh`, lancé par systemd,
# sous root : seul root lit les secrets. LES SECRETS (les deux adresses de signal, la clé
# d'API lecture-écriture) vivent dans /etc/senpai/signal_vie.env (600, root), posés par
# Max ; ils ne passent jamais en argument d'une commande (visible de tous par `ps`) ni
# au journal : curl les reçoit par son entrée standard (`--config -`).
#
# Un arrêt brutal ou un blocage n'exécute rien : les signaux cessent, Healthchecks.io
# prévient par courriel après le délai de grâce. C'est voulu.

set -euo pipefail

SECRETS="${SIGNAL_VIE_SECRETS:-/etc/senpai/signal_vie.env}"
SANTE="${SIGNAL_VIE_SANTE:-http://127.0.0.1:8020/sante}"
API="${SIGNAL_VIE_API:-https://healthchecks.io/api/v3/checks}"
CURL="${SIGNAL_VIE_CURL:-curl}"
# Les champs de /sante qui doivent valoir « ok » pour que l'application soit saine.
CHAMPS_SAINS="application api base catalogue"

journal() {
  printf 'signal_vie %s\n' "$*"
}

# lire_secrets : HC_PING_MACHINE, HC_PING_APPLICATION, HC_CLE_API, sans `source` (rien
# n'est exécuté) ; jamais affichés.
lire_secrets() {
  [[ -r $SECRETS ]] || {
    journal "secrets absents ($SECRETS) : aucun signal"
    exit 1
  }
  local cle valeur
  while IFS='=' read -r cle valeur; do
    case $cle in
      HC_PING_MACHINE) HC_PING_MACHINE=$valeur ;;
      HC_PING_APPLICATION) HC_PING_APPLICATION=$valeur ;;
      HC_CLE_API) HC_CLE_API=$valeur ;;
    esac
  done <"$SECRETS"
  : "${HC_PING_MACHINE:?}" "${HC_PING_APPLICATION:?}" "${HC_CLE_API:?}"
}

# envoyer <url> [en-tête] : POST, l'adresse et l'en-tête par l'entrée standard de curl.
envoyer() {
  local url=$1 entete=${2:-} code
  code=$(
    {
      printf 'url = "%s"\n' "$url"
      [[ -z $entete ]] || printf 'header = "%s"\n' "$entete"
    } | "$CURL" --config - --silent --show-error --output /dev/null \
      --write-out '%{http_code}' --max-time 15 --retry 3 --request POST --data ''
  ) || code="${code:-000}"
  [[ $code == 2* ]]
}

uuid_de() {
  printf '%s' "${1##*/}"
}

application_saine() {
  local corps
  corps=$("$CURL" --silent --max-time 5 "$SANTE") || return 1
  python3 -c '
import json, sys
corps = json.loads(sys.argv[1])
sys.exit(0 if all(corps.get(c) == "ok" for c in sys.argv[2].split()) else 1)
' "$corps" "$CHAMPS_SAINS" 2>/dev/null
}

signal_machine() {
  if envoyer "$HC_PING_MACHINE"; then
    journal "machine : signal envoyé"
  else
    journal "machine : signal non remis"
  fi
}

signal_application() {
  if ! application_saine; then
    journal "application : pas saine, aucun signal"
  elif envoyer "$HC_PING_APPLICATION"; then
    journal "application : saine, signal envoyé"
  else
    journal "application : saine, signal non remis"
  fi
}

# Au démarrage : un signal la sort de la pause (un « /start » seul ne le fait pas), puis
# « /start » : sans application saine dans le délai de grâce, le contrôle tombe.
signal_demarrage() {
  if envoyer "$HC_PING_APPLICATION" && envoyer "$HC_PING_APPLICATION/start"; then
    journal "démarrage : application attendue dans le délai de grâce"
  else
    journal "démarrage : signal non remis"
    return 1
  fi
}

pause() {
  local nom=$1 ping=$2
  if envoyer "$API/$(uuid_de "$ping")/pause" "X-Api-Key: $HC_CLE_API"; then
    journal "$nom : en pause"
  else
    journal "$nom : pause non remise"
    return 1
  fi
}

signal_pause() {
  local qui=${1:-tous} code=0
  case $qui in
    tous)
      pause application "$HC_PING_APPLICATION" || code=1
      pause machine "$HC_PING_MACHINE" || code=1
      ;;
    application) pause application "$HC_PING_APPLICATION" || code=1 ;;
    *)
      journal "pause : « application » ou rien"
      return 2
      ;;
  esac
  return "$code"
}

principal_signal() {
  local action=${1:-}
  lire_secrets
  case $action in
    machine) signal_machine ;;
    application) signal_application ;;
    demarrage) signal_demarrage ;;
    pause) signal_pause "${2:-tous}" ;;
    *)
      journal "action attendue : machine, application, demarrage ou pause"
      exit 2
      ;;
  esac
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  principal_signal "$@"
fi
