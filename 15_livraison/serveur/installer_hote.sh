#!/usr/bin/env bash
# L'installation du serveur : une machine Ubuntu 24.04 vide devient l'hôte de la pile.
#
#   scp installer_hote.sh <serveur>: && ssh <serveur> sudo bash installer_hote.sh
#
# Idempotent : un second passage ne change rien, rend 0 et finit par « changements : 0 ».
# Sans aucun secret. Le journal est la sortie standard : chaque ligne est horodatée (UTC)
# et dit ce qui a été fait, ou trouvé déjà fait.
#
# CE QUE FAIT LE SCRIPT, dans l'ordre :
#   1. le système : fuseau UTC, paquets à jour, outils de base, locale fr_FR.UTF-8 ;
#   2. un fichier d'échange de 2 Go, vm.swappiness = 10 ;
#   3. les journaux : journald plafonné à 500 Mo, rotation des journaux des conteneurs ;
#   4. Docker (dépôt officiel, clé vérifiée, versions du poste, retenues), l'utilisateur
#      dans le groupe docker ;
#   5. PostgreSQL 16 et pgvector 0.6.0 (paquets d'Ubuntu, pgvector retenu), le cluster
#      en fr_FR.UTF-8, l'écoute sur localhost et docker0, pg_hba.conf, le démarrage
#      après Docker ;
#   6. le pare-feu (ufw : 22 limité ; 5432 depuis les seuls sous-réseaux du projet, vers
#      docker0) et fail2ban ;
#   7. les mises à jour de sécurité automatiques, sans redémarrage automatique ;
#   8. uv, pour l'utilisateur ;
#   9. le clone du dépôt, en lecture seule, à l'étiquette la plus récente de main.
#
# CE QUE LE SCRIPT NE FAIT PAS : aucune base ni aucun rôle applicatifs, aucun fichier
# .env, aucun secret, aucun cache du modèle, aucun fichier de la sonde, aucune image du
# projet, aucun `livrer deployer`, ni les ports 80 et 443. Il ne supprime jamais un
# cluster PostgreSQL qui porte une base.

set -euo pipefail

# --- Versions et valeurs épinglées --------------------------------------------------

UTILISATEUR="max"
CODENAME_ATTENDU="noble"

# Docker : les versions du poste (dépôt officiel, Ubuntu 24.04), retenues.
DOCKER_VERSION="5:29.6.2-1~ubuntu.24.04~noble"
CONTAINERD_VERSION="2.2.6-1~ubuntu.24.04~noble"
COMPOSE_VERSION="5.3.1-1~ubuntu.24.04~noble"
BUILDX_VERSION="0.35.0-1~ubuntu.24.04~noble"
DOCKER_CLE_URL="https://download.docker.com/linux/ubuntu/gpg"
DOCKER_CLE_EMPREINTE="9DC858229FC7DD38854AE2D88D81803C0EBFCD88"
DOCKER_CLE="/etc/apt/keyrings/docker.asc"

# PostgreSQL : les paquets d'Ubuntu ; pgvector retenu, les mineures de PostgreSQL permises.
PG_MAJEURE="16"
PG_CLUSTER="main"
PGVECTOR_VERSION="0.6.0-1"
PG_LOCALE="fr_FR.UTF-8"
# Le paramètre timezone de la base reste celui du poste : il fait le rendu texte des
# dates (donc les empreintes du transfert) et les valeurs par défaut horodatées. Le
# système et les journaux de PostgreSQL sont en UTC.
PG_FUSEAU="Europe/Paris"
PG_FUSEAU_JOURNAL="Etc/UTC"
# La méthode de l'accès local par le socket (`local all all`).
PG_METHODE_LOCALE="scram-sha-256"

# L'adresse par laquelle les conteneurs joignent l'hôte (host-gateway : le pont docker0).
ADRESSE_DOCKER0="172.17.0.1"
RESEAU_DOCKER0="172.17.0.1/16"

# uv : la version du poste. L'installeur officiel ne vérifie pas l'archive qu'il
# télécharge : son empreinte et celles des deux binaires installés sont épinglées.
UV_VERSION="0.9.17"
UV_INSTALLEUR_URL="https://astral.sh/uv/${UV_VERSION}/install.sh"
UV_INSTALLEUR_SHA256="57dc1fb1828ed9743579af01fa8e6e641660c03411f099d2eaafa4845a62ab0e"
UV_SHA256="7c84c6959be0e4aa3d82609c13670ea7978ddf8306b5392b1d93067eda9549d8"
UVX_SHA256="f28f05593cab3bf0a84fad73eae7322f1f18463e9f238a06201ef8d8a29a5a2c"

# Le dépôt public, cloné en HTTPS sans identifiant ; l'envoi rendu impossible.
DEPOT_URL="https://github.com/TheMaxfly/certification-Dev_IA.git"
ENVOI_INTERDIT="ENVOI_INTERDIT"

ECHANGE="/swapfile"
ECHANGE_TAILLE="2G"

# --- Journal et écritures -----------------------------------------------------------

CHANGEMENTS=0
ECRIT=0

journal() {
  printf '%s  %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"
}

change() {
  CHANGEMENTS=$((CHANGEMENTS + 1))
  journal "fait : $*"
}

deja() {
  journal "déjà : $*"
}

echec() {
  journal "ÉCHEC : $*" >&2
  exit 1
}

# ecrire <chemin> <mode> <propriétaire:groupe> : le contenu vient de l'entrée standard.
# N'écrit que s'il diffère ; ECRIT dit si le fichier a changé.
ecrire() {
  local chemin=$1 mode=$2 proprietaire=$3 tmp
  tmp=$(mktemp)
  cat >"$tmp"
  if [[ -f $chemin ]] && cmp -s "$tmp" "$chemin"; then
    rm -f "$tmp"
    ECRIT=0
    deja "$chemin"
    return 0
  fi
  install -D -m "$mode" -o "${proprietaire%%:*}" -g "${proprietaire##*:}" "$tmp" "$chemin"
  rm -f "$tmp"
  ECRIT=1
  change "$chemin écrit"
}

paquet_version() {
  # shellcheck disable=SC2016  # le format de dpkg-query, pas une expansion du shell
  dpkg-query -W -f='${Status} ${Version}\n' "$1" 2>/dev/null |
    awk '$3 == "installed" { print $4 }'
}

apt_installer() {
  DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get install -y -q \
    -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold "$@"
}

# installer_paquets <paquet>… : seulement ceux qui manquent.
installer_paquets() {
  local manquants=() p
  for p in "$@"; do
    [[ -n $(paquet_version "$p") ]] || manquants+=("$p")
  done
  if ((${#manquants[@]} == 0)); then
    deja "paquets présents : $*"
    return 0
  fi
  apt_installer "${manquants[@]}"
  change "paquets installés : ${manquants[*]}"
}

# retenir <paquet>… : `apt-mark hold`, seulement ceux qui ne le sont pas.
retenir() {
  local retenus p
  retenus=$(apt-mark showhold)
  for p in "$@"; do
    if grep -qx "$p" <<<"$retenus"; then
      deja "$p retenu"
    else
      apt-mark hold "$p" >/dev/null
      change "$p retenu"
    fi
  done
}

service_actif() {
  local s=$1
  if ! systemctl is-enabled --quiet "$s"; then
    systemctl enable "$s" >/dev/null 2>&1
    change "$s activé au démarrage"
  fi
  if ! systemctl is-active --quiet "$s"; then
    systemctl start "$s"
    change "$s démarré"
  fi
}

comme_utilisateur() {
  runuser -u "$UTILISATEUR" -- env HOME="/home/$UTILISATEUR" "$@"
}

# --- 1. Le système ------------------------------------------------------------------

etape_systeme() {
  journal "== 1. système"
  local codename fuseau a_monter
  codename=$(awk -F= '$1 == "VERSION_CODENAME" { gsub(/"/, "", $2); print $2 }' /etc/os-release)
  [[ $codename == "$CODENAME_ATTENDU" ]] ||
    echec "Ubuntu $codename : le script est écrit pour $CODENAME_ATTENDU (versions épinglées)"
  id "$UTILISATEUR" >/dev/null 2>&1 || echec "utilisateur $UTILISATEUR absent"

  fuseau=$(timedatectl show -p Timezone --value)
  if [[ $fuseau == "Etc/UTC" || $fuseau == "UTC" ]]; then
    deja "fuseau $fuseau"
  else
    timedatectl set-timezone Etc/UTC
    change "fuseau Etc/UTC (était $fuseau)"
  fi

  DEBIAN_FRONTEND=noninteractive apt-get update -q >/dev/null
  a_monter=$(apt-get -s -q upgrade | grep -c '^Inst ' || true)
  if ((a_monter > 0)); then
    DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get upgrade -y -q \
      -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold
    change "$a_monter paquet(s) mis à jour (les paquets retenus ne bougent pas)"
  else
    deja "paquets à jour"
  fi

  installer_paquets git make curl ca-certificates gnupg locales ufw fail2ban \
    python3-systemd unattended-upgrades

  # Avant le paquet de PostgreSQL : le cluster est créé dans cette locale.
  if grep -qx 'fr_FR.utf8' <<<"$(locale -a)"; then
    deja "locale $PG_LOCALE"
  else
    locale-gen "$PG_LOCALE" >/dev/null
    change "locale $PG_LOCALE générée"
  fi
}

# --- 2. Le fichier d'échange --------------------------------------------------------

etape_echange() {
  journal "== 2. échange"
  if grep -qx "$ECHANGE" <<<"$(swapon --show=NAME --noheadings)"; then
    deja "échange $ECHANGE actif"
  else
    if [[ ! -f $ECHANGE ]]; then
      fallocate -l "$ECHANGE_TAILLE" "$ECHANGE"
      chmod 600 "$ECHANGE"
      mkswap "$ECHANGE" >/dev/null
      change "$ECHANGE créé ($ECHANGE_TAILLE)"
    fi
    swapon "$ECHANGE"
    change "échange $ECHANGE activé"
  fi
  if grep -qE "^${ECHANGE}[[:space:]]" /etc/fstab; then
    deja "$ECHANGE dans /etc/fstab"
  else
    printf '%s none swap sw 0 0\n' "$ECHANGE" >>/etc/fstab
    change "$ECHANGE ajouté à /etc/fstab"
  fi
  ecrire /etc/sysctl.d/90-senpai.conf 644 root:root <<'FIN'
# Écrit par 15_livraison/serveur/installer_hote.sh.
vm.swappiness = 10
FIN
  if [[ $(sysctl -n vm.swappiness) != 10 ]]; then
    sysctl -q -w vm.swappiness=10
    change "vm.swappiness = 10"
  fi
}

# --- 3. Les journaux ----------------------------------------------------------------

etape_journaux() {
  journal "== 3. journaux"
  ecrire /etc/systemd/journald.conf.d/90-senpai.conf 644 root:root <<'FIN'
# Écrit par 15_livraison/serveur/installer_hote.sh.
[Journal]
SystemMaxUse=500M
FIN
  if ((ECRIT)); then
    systemctl restart systemd-journald
  fi
  # Avant Docker : le démon démarre avec la rotation. Magasin d'images par défaut.
  ecrire /etc/docker/daemon.json 644 root:root <<'FIN'
{
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "10m",
    "max-file": "3"
  }
}
FIN
  if ((ECRIT)) && systemctl is-active --quiet docker; then
    systemctl restart docker
    journal "docker relancé (rotation des journaux)"
  fi
}

# --- 4. Docker ----------------------------------------------------------------------

empreinte_cle() {
  gpg --show-keys --with-colons "$1" 2>/dev/null | awk -F: '/^fpr/ { print $10; exit }'
}

etape_docker() {
  journal "== 4. Docker"
  local tmp arch adresse
  if [[ ! -f $DOCKER_CLE ]]; then
    tmp=$(mktemp)
    curl -fsSL "$DOCKER_CLE_URL" -o "$tmp"
    [[ $(empreinte_cle "$tmp") == "$DOCKER_CLE_EMPREINTE" ]] ||
      echec "clé du dépôt Docker : empreinte inattendue"
    install -D -m 644 "$tmp" "$DOCKER_CLE"
    rm -f "$tmp"
    change "clé du dépôt Docker posée"
  fi
  [[ $(empreinte_cle "$DOCKER_CLE") == "$DOCKER_CLE_EMPREINTE" ]] ||
    echec "$DOCKER_CLE : empreinte inattendue"
  deja "clé du dépôt Docker vérifiée ($DOCKER_CLE_EMPREINTE)"

  arch=$(dpkg --print-architecture)
  ecrire /etc/apt/sources.list.d/docker.list 644 root:root <<FIN
deb [arch=${arch} signed-by=${DOCKER_CLE}] https://download.docker.com/linux/ubuntu ${CODENAME_ATTENDU} stable
FIN
  if ((ECRIT)); then
    DEBIAN_FRONTEND=noninteractive apt-get update -q >/dev/null
  fi

  if [[ $(paquet_version docker-ce) == "$DOCKER_VERSION" &&
    $(paquet_version docker-ce-cli) == "$DOCKER_VERSION" &&
    $(paquet_version containerd.io) == "$CONTAINERD_VERSION" &&
    $(paquet_version docker-compose-plugin) == "$COMPOSE_VERSION" &&
    $(paquet_version docker-buildx-plugin) == "$BUILDX_VERSION" ]]; then
    deja "Docker aux versions épinglées"
  else
    apt-mark unhold docker-ce docker-ce-cli containerd.io docker-compose-plugin \
      docker-buildx-plugin >/dev/null 2>&1 || true
    apt_installer --allow-change-held-packages \
      "docker-ce=$DOCKER_VERSION" "docker-ce-cli=$DOCKER_VERSION" \
      "containerd.io=$CONTAINERD_VERSION" "docker-compose-plugin=$COMPOSE_VERSION" \
      "docker-buildx-plugin=$BUILDX_VERSION"
    change "Docker installé aux versions épinglées"
  fi
  retenir docker-ce docker-ce-cli containerd.io docker-compose-plugin docker-buildx-plugin
  service_actif docker

  if grep -qw docker <<<"$(id -nG "$UTILISATEUR")"; then
    deja "$UTILISATEUR dans le groupe docker"
  else
    usermod -aG docker "$UTILISATEUR"
    change "$UTILISATEUR ajouté au groupe docker"
  fi

  adresse=$(ip -4 -o addr show docker0 | awk '{ print $4 }')
  [[ $adresse == "$RESEAU_DOCKER0" ]] ||
    echec "docker0 a l'adresse ${adresse:-aucune}, $RESEAU_DOCKER0 attendue"
  deja "docker0 = $adresse"
}

# --- 5. PostgreSQL ------------------------------------------------------------------

requete_postgres() {
  runuser -u postgres -- psql -X -A -t -q -d postgres -c "$1"
}

cluster_existe() {
  [[ -n $(pg_lsclusters -h 2>/dev/null | awk -v v="$PG_MAJEURE" -v c="$PG_CLUSTER" \
    '$1 == v && $2 == c') ]]
}

cluster_en_marche() {
  [[ $(pg_lsclusters -h | awk -v v="$PG_MAJEURE" -v c="$PG_CLUSTER" \
    '$1 == v && $2 == c { print $4 }') == online ]]
}

# Le cluster 16/main dans la locale du poste. Un cluster existant dans une autre locale
# n'est recréé que s'il ne porte aucune base hors postgres, template0 et template1 ;
# sinon, refus : le script ne supprime jamais une base.
preparer_cluster() {
  local locale autres
  if ! cluster_existe; then
    pg_createcluster --locale "$PG_LOCALE" "$PG_MAJEURE" "$PG_CLUSTER" >/dev/null
    change "cluster $PG_MAJEURE/$PG_CLUSTER créé en $PG_LOCALE"
    return 0
  fi
  if ! cluster_en_marche; then
    pg_ctlcluster "$PG_MAJEURE" "$PG_CLUSTER" start
  fi
  locale=$(requete_postgres "SELECT datcollate FROM pg_database WHERE datname = 'template1'")
  if [[ $locale == "$PG_LOCALE" ]]; then
    deja "cluster $PG_MAJEURE/$PG_CLUSTER en $PG_LOCALE"
    return 0
  fi
  autres=$(requete_postgres "SELECT count(*) FROM pg_database WHERE datname NOT IN ('postgres', 'template0', 'template1')")
  if [[ $autres != 0 ]]; then
    echec "cluster $PG_MAJEURE/$PG_CLUSTER en $locale, avec $autres base(s) hors postgres, template0 et template1 : jamais recréé"
  fi
  pg_dropcluster --stop "$PG_MAJEURE" "$PG_CLUSTER"
  pg_createcluster --locale "$PG_LOCALE" "$PG_MAJEURE" "$PG_CLUSTER" >/dev/null
  change "cluster $PG_MAJEURE/$PG_CLUSTER vide, en $locale, recréé en $PG_LOCALE"
}

est_bouclage() {
  [[ $1 =~ ^127\.[0-9]+\.[0-9]+\.[0-9]+$ || $1 == "::1" ]]
}

# L'écoute attendue : les adresses que rend `localhost` (la résolution que fait
# PostgreSQL pour `listen_addresses`), toutes du bouclage (127.0.0.0/8, ::1), plus
# docker0 ; rien d'autre. Une adresse de `localhost` hors du bouclage est un refus.
ecouter_seulement_ici() {
  local lues attendu adresse attendues=()
  while read -r adresse; do
    [[ -n $adresse ]] || continue
    est_bouclage "$adresse" ||
      echec "localhost rend $adresse, hors du bouclage (127.0.0.0/8, ::1)"
    if [[ $adresse == *:* ]]; then
      attendues+=("[$adresse]")
    else
      attendues+=("$adresse")
    fi
  done <<<"$(getent ahosts localhost | awk '{ print $1 }' | sort -u)"
  ((${#attendues[@]} > 0)) || echec "localhost ne rend aucune adresse"
  attendues+=("$ADRESSE_DOCKER0")
  lues=$(ss -ltnH 'sport = :5432' | awk '{ print $4 }' | sed 's/:5432$//' | sort -u | tr '\n' ' ')
  attendu=$(printf '%s\n' "${attendues[@]}" | sort -u | tr '\n' ' ')
  [[ $lues == "$attendu" ]] ||
    echec "PostgreSQL écoute sur « $lues », attendu « $attendu »"
  deja "PostgreSQL écoute sur $lues"
}

etape_postgresql() {
  journal "== 5. PostgreSQL"
  local conf="/etc/postgresql/$PG_MAJEURE/$PG_CLUSTER" relancer=0 recharger=0 avant

  # Le paquet ne crée pas le cluster : le script le crée, dans la locale du poste.
  installer_paquets postgresql-common
  ecrire /etc/postgresql-common/createcluster.d/90-senpai.conf 644 root:root <<'FIN'
# Écrit par 15_livraison/serveur/installer_hote.sh : le cluster est créé par le script.
create_main_cluster = false
FIN
  installer_paquets "postgresql-$PG_MAJEURE" "postgresql-client-$PG_MAJEURE"
  if [[ $(paquet_version "postgresql-$PG_MAJEURE-pgvector") == "$PGVECTOR_VERSION" ]]; then
    deja "pgvector $PGVECTOR_VERSION"
  else
    apt_installer --allow-change-held-packages \
      "postgresql-$PG_MAJEURE-pgvector=$PGVECTOR_VERSION"
    change "pgvector $PGVECTOR_VERSION installé"
  fi
  retenir "postgresql-$PG_MAJEURE-pgvector"

  avant=$CHANGEMENTS
  preparer_cluster
  if ((CHANGEMENTS != avant)); then
    relancer=1
  fi

  ecrire "$conf/conf.d/90-senpai.conf" 644 postgres:postgres <<FIN
# Écrit par 15_livraison/serveur/installer_hote.sh.
# localhost et docker0 (host-gateway) : jamais d'écoute générale.
listen_addresses = 'localhost,${ADRESSE_DOCKER0}'
timezone = '${PG_FUSEAU}'
log_timezone = '${PG_FUSEAU_JOURNAL}'
FIN
  if ((ECRIT)); then
    relancer=1
  fi

  # Les sous-réseaux fixes des Compose du 11 (API), du 12 (catalogue, application) et
  # du 13 (sonde), base par base, rôle par rôle ; rien de plus large.
  ecrire "$conf/pg_hba.conf" 640 postgres:postgres <<FIN
# Écrit par 15_livraison/serveur/installer_hote.sh — ne pas modifier à la main.
# TYPE  DATABASE        USER            ADDRESS                 METHOD
local   all             postgres                                peer
local   all             all                                     ${PG_METHODE_LOCALE}
host    all             all             127.0.0.1/32            scram-sha-256
host    all             all             ::1/128                 scram-sha-256
local   replication     all                                     peer
host    replication     all             127.0.0.1/32            scram-sha-256
host    replication     all             ::1/128                 scram-sha-256
host    apimanga        modele_api      172.30.11.0/24          scram-sha-256
host    apimanga        manga_api       172.30.2.0/24           scram-sha-256
host    apimanga        app_conseiller  172.30.12.0/24          scram-sha-256
host    apimanga        verif_lecture   172.30.14.0/24          scram-sha-256
FIN
  if ((ECRIT)); then
    recharger=1
  fi

  # L'écoute sur docker0 exige le pont : PostgreSQL démarre après Docker.
  ecrire "/etc/systemd/system/postgresql@$PG_MAJEURE-$PG_CLUSTER.service.d/apres-docker.conf" \
    644 root:root <<'FIN'
# Écrit par 15_livraison/serveur/installer_hote.sh : l'écoute sur docker0 exige le pont.
[Unit]
After=docker.service
Wants=docker.service
FIN
  if ((ECRIT)); then
    systemctl daemon-reload
    relancer=1
  fi

  service_actif postgresql
  if ((relancer)); then
    systemctl restart "postgresql@$PG_MAJEURE-$PG_CLUSTER"
    journal "PostgreSQL relancé"
  elif ((recharger)); then
    systemctl reload "postgresql@$PG_MAJEURE-$PG_CLUSTER"
    journal "PostgreSQL rechargé"
  fi
  if ! cluster_en_marche; then
    systemctl start "postgresql@$PG_MAJEURE-$PG_CLUSTER"
    change "PostgreSQL démarré"
  fi
  ecouter_seulement_ici
}

# --- 6. Le pare-feu -----------------------------------------------------------------

# regle_ufw <règle> : ufw dit « Skipping adding existing rule » pour une règle déjà là,
# « Rules updated » (inactif) ou « Rule added » (actif) pour une règle neuve.
regle_ufw() {
  local sortie
  sortie=$(ufw "$@")
  if grep -q '^Skipping' <<<"$sortie"; then
    deja "ufw $*"
  else
    change "ufw $*"
  fi
}

etape_pare_feu() {
  journal "== 6. pare-feu"
  local etat reseau
  etat=$(ufw status verbose)
  if grep -q 'Default: deny (incoming), allow (outgoing)' <<<"$etat"; then
    deja "ufw : entrée refusée, sortie admise"
  else
    ufw default deny incoming >/dev/null
    ufw default allow outgoing >/dev/null
    change "ufw : entrée refusée, sortie admise"
  fi
  # 22 avant l'activation, avec limitation de débit. Rien pour 80 ni 443 ici.
  regle_ufw limit 22/tcp
  # Les conteneurs du projet joignent la base de l'hôte par docker0 : la chaîne INPUT
  # s'applique. Une règle par sous-réseau qui joint la base, vers docker0 seulement.
  for reseau in 172.30.11.0/24 172.30.2.0/24 172.30.12.0/24 172.30.14.0/24; do
    regle_ufw allow in proto tcp from "$reseau" to "$ADRESSE_DOCKER0" port 5432
  done
  if grep -q '^Status: active' <<<"$(ufw status)"; then
    deja "ufw actif"
  else
    ufw --force enable >/dev/null
    change "ufw activé"
  fi

  ecrire /etc/fail2ban/jail.d/90-senpai.conf 644 root:root <<'FIN'
# Écrit par 15_livraison/serveur/installer_hote.sh.
[sshd]
enabled = true
FIN
  service_actif fail2ban
  if ((ECRIT)); then
    systemctl restart fail2ban
  fi
}

# --- 7. Les mises à jour de sécurité ------------------------------------------------

etape_mises_a_jour() {
  journal "== 7. mises à jour"
  ecrire /etc/apt/apt.conf.d/20auto-upgrades 644 root:root <<'FIN'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
FIN
  # L'origine sécurité d'Ubuntu seule ; jamais de redémarrage automatique.
  ecrire /etc/apt/apt.conf.d/52senpai-unattended 644 root:root <<'FIN'
// Écrit par 15_livraison/serveur/installer_hote.sh.
#clear Unattended-Upgrade::Allowed-Origins;
#clear Unattended-Upgrade::Origins-Pattern;
Unattended-Upgrade::Allowed-Origins {
        "${distro_id}:${distro_codename}-security";
};
Unattended-Upgrade::Automatic-Reboot "false";
FIN
  service_actif unattended-upgrades
}

# --- 8. uv --------------------------------------------------------------------------

etape_uv() {
  journal "== 8. uv"
  local maison="/home/$UTILISATEUR" tmp
  if [[ -x $maison/.local/bin/uv ]] &&
    [[ $(sha256sum "$maison/.local/bin/uv" | awk '{ print $1 }') == "$UV_SHA256" ]]; then
    deja "uv $UV_VERSION ($maison/.local/bin/uv)"
  else
    tmp=$(mktemp)
    curl -fsSL "$UV_INSTALLEUR_URL" -o "$tmp"
    [[ $(sha256sum "$tmp" | awk '{ print $1 }') == "$UV_INSTALLEUR_SHA256" ]] ||
      echec "installeur de uv $UV_VERSION : empreinte inattendue"
    chmod 644 "$tmp"
    comme_utilisateur sh "$tmp"
    rm -f "$tmp"
    change "uv $UV_VERSION installé pour $UTILISATEUR"
  fi
  [[ $(sha256sum "$maison/.local/bin/uv" | awk '{ print $1 }') == "$UV_SHA256" ]] ||
    echec "uv : empreinte du binaire inattendue"
  [[ $(sha256sum "$maison/.local/bin/uvx" | awk '{ print $1 }') == "$UVX_SHA256" ]] ||
    echec "uvx : empreinte du binaire inattendue"
}

# --- 9. Le clone --------------------------------------------------------------------

etape_clone() {
  journal "== 9. clone"
  local clone="/home/$UTILISATEUR/certification-Dev_IA" etiquette lue
  if [[ ! -d $clone/.git ]]; then
    comme_utilisateur git clone -q --branch main "$DEPOT_URL" "$clone"
    etiquette=$(comme_utilisateur git -C "$clone" describe --tags --abbrev=0 origin/main)
    [[ $(comme_utilisateur git -C "$clone" cat-file -t "refs/tags/$etiquette") == tag ]] ||
      echec "étiquette $etiquette non annotée"
    comme_utilisateur git -C "$clone" checkout -q -B main "refs/tags/$etiquette"
    change "dépôt cloné dans $clone, main à l'étiquette $etiquette"
  else
    deja "clone présent : $clone (jamais déplacé par ce script)"
  fi
  lue=$(comme_utilisateur git -C "$clone" remote get-url origin)
  [[ $lue == "$DEPOT_URL" ]] || echec "clone : adresse $lue, $DEPOT_URL attendue"
  if [[ $(comme_utilisateur git -C "$clone" remote get-url --push origin) == "$ENVOI_INTERDIT" ]]; then
    deja "envoi rendu impossible"
  else
    comme_utilisateur git -C "$clone" remote set-url --push origin "$ENVOI_INTERDIT"
    change "envoi rendu impossible (adresse d'envoi : $ENVOI_INTERDIT)"
  fi
  [[ -z $(comme_utilisateur git -C "$clone" config --get credential.helper || true) ]] ||
    echec "clone : un credential.helper est configuré"
  [[ $(comme_utilisateur git -C "$clone" branch --show-current) == main ]] ||
    echec "clone : pas sur main"
  etiquette=$(comme_utilisateur git -C "$clone" describe --exact-match --tags HEAD 2>/dev/null || true)
  [[ -n $etiquette ]] || echec "clone : HEAD n'est à aucune étiquette"
  deja "clone sur main, à l'étiquette $etiquette, $(comme_utilisateur git -C "$clone" rev-parse --short HEAD)"
}

# --- Relevé final -------------------------------------------------------------------

releve() {
  journal "== relevé"
  journal "docker $(docker version --format '{{.Server.Version}}') ; $(docker compose version)"
  journal "$(psql --version)"
  journal "vector disponible : $(requete_postgres "SELECT default_version FROM pg_available_extensions WHERE name = 'vector'")"
  journal "PostgreSQL : $(requete_postgres "SELECT string_agg(name || '=' || setting, ' ; ' ORDER BY name) FROM pg_settings WHERE name IN ('DateStyle', 'TimeZone', 'default_text_search_config', 'lc_messages', 'listen_addresses', 'log_timezone', 'server_version')")"
  journal "bases : $(requete_postgres "SELECT string_agg(datname || ' ' || datcollate, ' ; ' ORDER BY datname) FROM pg_database")"
  journal "retenus : $(apt-mark showhold | tr '\n' ' ')"
  journal "échange : $(swapon --show=NAME,SIZE --noheadings | tr -s ' ') ; vm.swappiness = $(sysctl -n vm.swappiness)"
  journal "ufw : $(ufw status | tr '\n' ' ' | tr -s ' ')"
  journal "fail2ban : $(fail2ban-client status | grep 'Jail list' | sed 's/.*:[[:space:]]*//')"
  journal "uv : $("/home/$UTILISATEUR/.local/bin/uv" --version)"
  journal "disque / : $(df -B1 --output=used,avail / | tail -1 | tr -s ' ') (octets occupés, libres)"
}

principal() {
  [[ $EUID -eq 0 ]] || echec "à lancer sous sudo"
  local empreinte
  empreinte=$(sha256sum "$0" | awk '{ print $1 }')
  cd /
  journal "installation du serveur — $(hostname) — script $empreinte"
  etape_systeme
  etape_echange
  etape_journaux
  etape_docker
  etape_postgresql
  etape_pare_feu
  etape_mises_a_jour
  etape_uv
  etape_clone
  releve
  journal "changements : $CHANGEMENTS"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  principal "$@"
fi
