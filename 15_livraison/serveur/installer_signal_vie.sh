#!/usr/bin/env bash
# Le signal de vie du serveur vers Healthchecks.io : le script et ses unités systemd.
#
#   sudo bash 15_livraison/serveur/installer_signal_vie.sh
#
# Lancé depuis le clone du serveur, à l'étiquette, APRÈS le geste de Max : le fichier
# des secrets /etc/senpai/signal_vie.env (dossier 700, fichier 600, root), qui porte
# HC_PING_MACHINE, HC_PING_APPLICATION et HC_CLE_API. Le script en vérifie la présence,
# le mode et le propriétaire, jamais le contenu. Idempotent : un second passage finit
# par « changements : 0 ». Le journal est la sortie standard, horodatée (UTC).
#
# CE QU'IL POSE :
#   - /usr/local/lib/senpai/signal_vie.sh (root, 755) ;
#   - cinq unités dans /etc/systemd/system : senpai-signal-arret.service (au démarrage,
#     « application » attendue ; à l'arrêt propre, la pause), et pour « machine » (toutes
#     les 5 min) et « application » (chaque minute), un service et sa minuterie ;
#   - les trois activées au démarrage et lancées.
# Les contrôles chez Healthchecks.io (période, grâce, courriel) sont réglés par Max dans
# son interface : « machine » 5 min / 5 min, « application » 1 min / 5 min.

set -euo pipefail

ICI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=SCRIPTDIR/installer_hote.sh
source "$ICI/installer_hote.sh"

SECRETS_DOSSIER="/etc/senpai"
SECRETS="$SECRETS_DOSSIER/signal_vie.env"
DESTINATION="/usr/local/lib/senpai"
UNITES=(
  senpai-signal-arret.service
  senpai-signal-machine.service
  senpai-signal-machine.timer
  senpai-signal-application.service
  senpai-signal-application.timer
)
A_ACTIVER=(senpai-signal-arret.service senpai-signal-machine.timer senpai-signal-application.timer)

# Présence, taille non nulle, modes, propriétaire : jamais le contenu.
verifier_secrets() {
  [[ -d $SECRETS_DOSSIER && -f $SECRETS && -s $SECRETS ]] ||
    echec "$SECRETS absent ou vide : le geste de Max (les adresses et la clé) d'abord"
  [[ $(stat -c '%a %U:%G' "$SECRETS_DOSSIER") == "700 root:root" ]] ||
    echec "$SECRETS_DOSSIER : « 700 root:root » attendus"
  [[ $(stat -c '%a %U:%G' "$SECRETS") == "600 root:root" ]] ||
    echec "$SECRETS : « 600 root:root » attendus"
  deja "$SECRETS présent, 600 root:root (contenu non lu)"
}

etape_signal_vie() {
  journal "== signal de vie"
  verifier_secrets
  local recharger=0 u
  install -d -m 755 -o root -g root "$DESTINATION"
  ecrire "$DESTINATION/signal_vie.sh" 755 root:root <"$ICI/signal_vie.sh"
  for u in "${UNITES[@]}"; do
    ecrire "/etc/systemd/system/$u" 644 root:root <"$ICI/systemd/$u"
    ((ECRIT)) && recharger=1
  done
  if ((recharger)); then
    systemctl daemon-reload
    change "systemd relu"
  fi
  for u in "${A_ACTIVER[@]}"; do
    service_actif "$u"
  done
}

releve_signal_vie() {
  journal "== relevé"
  local u
  for u in "${A_ACTIVER[@]}"; do
    journal "$u : $(systemctl is-enabled "$u" 2>/dev/null || true), $(systemctl is-active "$u" 2>/dev/null || true)"
  done
  journal "minuteries : $(systemctl list-timers 'senpai-signal-*' --no-legend | awk '{ print $NF }' | tr '\n' ' ')"
}

principal_signal_vie() {
  [[ $EUID -eq 0 ]] || echec "à lancer sous sudo"
  local empreinte
  empreinte=$(sha256sum "${BASH_SOURCE[0]}" | awk '{ print $1 }')
  cd /
  journal "signal de vie — $(hostname) — script $empreinte"
  etape_signal_vie
  releve_signal_vie
  journal "changements : $CHANGEMENTS"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  principal_signal_vie "$@"
fi
