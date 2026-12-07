#!/usr/bin/env bash
# Le proxy de l'accès des testeurs : Caddy, hors de la pile Compose, sur le serveur.
#
#   sudo bash 15_livraison/serveur/installer_proxy.sh paquet   # Caddy installé, arrêté
#   sudo bash 15_livraison/serveur/installer_proxy.sh acces    # le proxy ouvert
#
# Lancé depuis le clone du serveur, à l'étiquette : il copie le Caddyfile versionné à
# côté de lui. Idempotent : un second passage ne change rien et finit par
# « changements : 0 ». Sans aucun secret : il ne lit jamais le fichier de l'accès, il
# en vérifie la présence, le mode et le propriétaire. Le journal est la sortie standard,
# horodatée (UTC). Les fonctions communes viennent d'`installer_hote.sh`.
#
# PHASE `paquet` (avant que Max pose le mot de passe : il lui faut `caddy hash-password`) :
#   le dépôt officiel de Caddy (clé vérifiée), le paquet à la version épinglée, retenu ;
#   le service masqué avant l'installation et laissé masqué : RIEN N'ÉCOUTE.
#
# PHASE `acces` (après les gestes de Max : le fichier de l'accès, le pare-feu de Google) :
#   1. /etc/caddy/senpai_acces.caddy présent, non vide, mode 600, caddy:caddy ; sinon
#      refus, rien ne change ;
#   2. le Caddyfile copié, le dossier du journal ; `caddy validate` sous l'utilisateur
#      caddy ; un Caddyfile refusé : rien ne démarre ;
#   3. ufw : 80/tcp et 443/tcp admis (443/udp jamais) ;
#   4. le service démasqué, activé au démarrage, (re)lancé ; 80 et 443 écoutent.
#
# CE QU'IL NE FAIT PAS : il ne lit, n'écrit ni ne choisit aucun mot de passe ; il ne touche
# ni au pare-feu de Google, ni à la pile, ni aux autres règles d'ufw.

set -euo pipefail

ICI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=SCRIPTDIR/installer_hote.sh
source "$ICI/installer_hote.sh"

# --- Versions et valeurs épinglées --------------------------------------------------

CADDY_VERSION="2.11.9"
CADDY_CLE_URL="https://dl.cloudsmith.io/public/caddy/stable/gpg.key"
CADDY_CLE_EMPREINTE="65760C51EDEA2017CEA2CA15155B6D79CA56EA34"
CADDY_CLE="/etc/apt/keyrings/caddy.asc"
CADDY_DEPOT="https://dl.cloudsmith.io/public/caddy/stable/deb/debian"

CADDYFILE_SOURCE="$ICI/Caddyfile"
CADDYFILE="/etc/caddy/Caddyfile"
# Le fichier de l'accès : posé par Max, jamais lu ici.
ACCES="/etc/caddy/senpai_acces.caddy"
DOSSIER_JOURNAL="/var/log/caddy"

# --- La phase `paquet` --------------------------------------------------------------

phase_paquet() {
  journal "== proxy : le paquet"
  local tmp
  if [[ ! -f $CADDY_CLE ]]; then
    tmp=$(mktemp)
    curl -fsSL "$CADDY_CLE_URL" -o "$tmp"
    [[ $(empreinte_cle "$tmp") == "$CADDY_CLE_EMPREINTE" ]] ||
      echec "clé du dépôt de Caddy : empreinte inattendue"
    install -D -m 644 "$tmp" "$CADDY_CLE"
    rm -f "$tmp"
    change "clé du dépôt de Caddy posée"
  fi
  [[ $(empreinte_cle "$CADDY_CLE") == "$CADDY_CLE_EMPREINTE" ]] ||
    echec "$CADDY_CLE : empreinte inattendue"
  deja "clé du dépôt de Caddy vérifiée ($CADDY_CLE_EMPREINTE)"

  ecrire /etc/apt/sources.list.d/caddy-stable.list 644 root:root <<FIN
deb [signed-by=${CADDY_CLE}] ${CADDY_DEPOT} any-version main
FIN
  if ((ECRIT)); then
    DEBIAN_FRONTEND=noninteractive apt-get update -q >/dev/null
  fi

  if [[ $(paquet_version caddy) == "$CADDY_VERSION" ]]; then
    deja "caddy $CADDY_VERSION installé"
  else
    # Masqué avant l'installation : le paquet ne le démarre pas.
    systemctl mask caddy.service >/dev/null 2>&1
    apt-mark unhold caddy >/dev/null 2>&1 || true
    apt_installer --allow-change-held-packages "caddy=$CADDY_VERSION"
    change "caddy $CADDY_VERSION installé, service masqué"
  fi
  retenir caddy
  if [[ $(systemctl is-enabled caddy.service 2>/dev/null || true) == masked ]]; then
    deja "service caddy masqué"
  elif ! systemctl is-active --quiet caddy.service; then
    # Pas encore ouvert : la phase `acces` le démasque.
    systemctl mask caddy.service >/dev/null 2>&1
    change "service caddy masqué"
  else
    deja "service caddy en marche (phase acces déjà jouée)"
  fi
}

# --- La phase `acces` ---------------------------------------------------------------

# Présence, taille non nulle, mode, propriétaire : jamais le contenu.
verifier_acces() {
  [[ -f $ACCES && -s $ACCES ]] ||
    echec "$ACCES absent ou vide : le geste de Max (identifiant et empreinte) d'abord"
  local etat
  etat=$(stat -c '%a %U:%G' "$ACCES")
  [[ $etat == "600 caddy:caddy" ]] ||
    echec "$ACCES : mode et propriétaire $etat, « 600 caddy:caddy » attendus"
  deja "$ACCES présent, 600 caddy:caddy (contenu non lu)"
}

phase_acces() {
  journal "== proxy : l'accès"
  [[ $(paquet_version caddy) == "$CADDY_VERSION" ]] ||
    echec "caddy $CADDY_VERSION absent : la phase paquet d'abord"
  [[ -f $CADDYFILE_SOURCE ]] || echec "$CADDYFILE_SOURCE absent"
  verifier_acces

  install -d -m 750 -o caddy -g caddy "$DOSSIER_JOURNAL"
  ecrire "$CADDYFILE" 644 root:root <"$CADDYFILE_SOURCE"
  local change_caddyfile=$ECRIT
  runuser -u caddy -- env HOME=/var/lib/caddy \
    caddy validate --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1 ||
    echec "caddy validate refuse $CADDYFILE : rien n'est démarré"
  deja "caddy validate : $CADDYFILE accepté"

  regle_ufw allow 80/tcp
  regle_ufw allow 443/tcp

  if [[ $(systemctl is-enabled caddy.service 2>/dev/null || true) == masked ]]; then
    systemctl unmask caddy.service >/dev/null 2>&1
    change "service caddy démasqué"
  fi
  if systemctl is-active --quiet caddy.service && ((change_caddyfile)); then
    systemctl reload caddy.service
    change "caddy rechargé (Caddyfile changé)"
  fi
  service_actif caddy.service
  sleep 2
  local ecoute
  ecoute=$(ss -Htlnp 2>/dev/null | awk '/"caddy"/ { print $4 }' | sort -u | tr '\n' ' ')
  [[ $ecoute == *":80 "* && $ecoute == *":443 "* ]] ||
    echec "caddy n'écoute pas sur 80 et 443 (écoute : ${ecoute:-rien})"
  journal "caddy écoute : $ecoute"
}

releve_proxy() {
  journal "== relevé"
  journal "caddy : $(paquet_version caddy || true) ; service $(systemctl is-enabled caddy.service 2>/dev/null || true), $(systemctl is-active caddy.service 2>/dev/null || true)"
  journal "retenus : $(apt-mark showhold | tr '\n' ' ')"
  journal "ufw : $(ufw status | tr '\n' ' ' | tr -s ' ')"
}

principal_proxy() {
  [[ $EUID -eq 0 ]] || echec "à lancer sous sudo"
  local phase=${1:-}
  local empreinte
  empreinte=$(sha256sum "${BASH_SOURCE[0]}" | awk '{ print $1 }')
  cd /
  journal "proxy de l'accès — $(hostname) — phase ${phase:-?} — script $empreinte"
  case $phase in
    paquet) phase_paquet ;;
    acces) phase_acces ;;
    *) echec "phase attendue : paquet ou acces" ;;
  esac
  releve_proxy
  journal "changements : $CHANGEMENTS"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  principal_proxy "$@"
fi
