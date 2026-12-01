#!/usr/bin/env bash
# Essai des hooks pre-push et pre-commit sur des dépôts jetables et un distant
# nu : chaque scénario fait un VRAI push (ou un VRAI commit) et vérifie qu'il
# passe ou qu'il est refusé.
#   bash .githooks/tester.sh      → code 0 si tous les scénarios tiennent
# Les mots interdits sont construits à l'exécution : ce fichier ne les contient pas.
# De même, les clés de fournisseur sont FACTICES et construites à l'exécution.
set -uo pipefail

HOOKS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRAVAIL="$(mktemp -d)"
trap 'rm -rf "$TRAVAIL"' EXIT
NOM="Cl$(printf a)ude"
EDITEUR="Anthr$(printf o)pic"
CO="Co-Author$(printf e)d-By"
# Clés factices de la bonne forme, et valeurs « du poste » hors de tout motif. Les
# vraies variables du poste n'entrent pas dans l'essai : un HOME jetable porte un
# jeton Hugging Face factice, que les hooks lisent sans jamais l'afficher.
unset MISTRAL_API_KEY OPENAI_API_KEY HF_TOKEN HF_HOME API_MODELE_CLES APPLICATION_CLE_API
unset GRAFANA_SMTP_MOT_DE_PASSE APPLICATION_CLE_SESSION APP_CONSEILLER_MOT_DE_PASSE PGPASSFILE
unset APPLICATION_CLE_CATALOGUE API_KEYS APPLICATION_CLE_API_COMPTES
unset LANGFUSE_INIT_PROJECT_SECRET_KEY LANGFUSE_SECRET_KEY
export HOME="$TRAVAIL/maison"
mkdir -p "$HOME/.cache/huggingface"
JETON_POSTE="jeton-du-poste-pour-l-essai-0042"
printf '%s\n' "$JETON_POSTE" >"$HOME/.cache/huggingface/token"
ASPECT="hf_$(printf 'Ab3%.0s' $(seq 1 11))x"  # hf_ + 34 caractères
MISTRAL_FACTICE="Mq7$(printf 'Ab3dEf%.0s' $(seq 1 4))Zz9x5"            # 32 alphanumériques
OPENAI_FACTICE="sk-proj-$(printf 'Ab3dEf9h_K-%.0s' $(seq 1 14))Xy"   # sk-proj- + 156
HORS_MOTIF_M="valeur-factice-hors-motif-0042"
HORS_MOTIF_O="autre-valeur-factice-hors-motif-0043"
HORS_MOTIF_A="valeur-factice-de-l-application-0044"
HORS_MOTIF_T="valeur-factice-du-trousseau-0045"
CLE_ACCES_FACTICE="$(printf 'a1B2c3%.0s' $(seq 1 7))"  # 42 caractères
HORS_MOTIF_S="valeur-factice-de-la-session-0046"
HORS_MOTIF_C="valeur-factice-du-catalogue-0047"
HORS_MOTIF_D="valeur-factice-de-l-api-data-0048"
HORS_MOTIF_K="valeur-factice-des-comptes-0049"
HORS_MOTIF_L="valeur-factice-des-traces-0050"
# La forme réelle : « sk-lf- » et un identifiant de 36 caractères ; le motif d'OpenAI ne la
# voit pas (39 caractères après « sk- ») : seul celui des traces peut la refuser.
TRACES_FACTICE="sk-lf-1a2b3c4d-5e6f-4a7b-8c9d-$(printf '0e1f2a3b4c5d')"
MDP_ROLE="mot-de-passe-factice-du-role-0047"
ROLE_PG="app_conseiller"  # par variable : ce fichier ne tombe pas sous le motif d'une ligne recopiée
echecs=0

git init -q --bare -b main "$TRAVAIL/distant.git"
git clone -q "$TRAVAIL/distant.git" "$TRAVAIL/clone" 2>/dev/null
cd "$TRAVAIL/clone" || exit 1
git config user.name TheMaxfly
git config user.email max@example.invalid
git checkout -q -b main
mkdir -p .githooks
cp "$HOOKS/pre-push" .githooks/pre-push
cp "$HOOKS/cles-fournisseurs" .githooks/cles-fournisseurs
printf 'tech.txt\n' >.githooks/mentions-techniques
printf 'docs/permis.md\n' >.githooks/docs-versionnes
printf 'secret.md\n/docs/*\n!/docs/modeles/\n' >.git/info/exclude
ln -sf ../../.githooks/pre-push .git/hooks/pre-push
git add .githooks && git commit -q -m "socle"

scenario() {  # scenario <attendu : passe|refuse> <libellé> <commande…>
    # Un refus ne compte que s'il vient du hook (son message) : un push qui échoue
    # pour une autre raison est une erreur d'essai.
    local attendu="$1" libelle="$2" sortie
    shift 2
    "$@"
    if sortie=$(git push -q origin main 2>&1); then
        obtenu=passe
    elif grep -q "PUSH REFUSÉ" <<<"$sortie"; then
        obtenu=refuse
    else
        obtenu="erreur d'essai"
    fi
    if [ "$obtenu" = "$attendu" ]; then
        echo "  ok    $libelle ($obtenu)"
    else
        echo "  ÉCHEC $libelle : attendu $attendu, obtenu $obtenu"
        echecs=$((echecs + 1))
    fi
    git fetch -q origin && git reset -q --hard origin/main 2>/dev/null
}

ecrire() { mkdir -p "$(dirname "$1")"; printf '%s\n' "$2" >"$1"; git add -f "$1"; }

echo "Essai du hook pre-push"
scenario passe  "premier push, socle propre"        true
scenario passe  "commit ordinaire"                  eval 'ecrire a.txt "bonjour" && git commit -q -m "ajouter a"'
scenario refuse "co-auteur dans le message"         eval 'ecrire b.txt "x" && git commit -q -m "b" -m "$CO: $NOM <x@y>"'
scenario refuse "nom de l'outil dans un fichier"    eval 'ecrire c.md "rédigé avec $NOM Code" && git commit -q -m c'
scenario passe  "nom de l'éditeur, fichier technique" eval 'ecrire tech.txt "import ${EDITEUR,,}" && git commit -q -m tech'
scenario refuse "nom de l'éditeur, fichier ordinaire" eval 'ecrire d.py "import ${EDITEUR,,}" && git commit -q -m d'
scenario refuse "marqueur d'auteur, fichier technique" eval 'ecrire tech.txt "$CO: quelqu un" && git commit -q -m tech2'
scenario refuse "autre auteur"                      eval 'ecrire e.txt "x" && git commit -q -m e --author="Autre <a@b.invalid>"'
scenario refuse "fichier sous l'exclusion locale"   eval 'ecrire secret.md "x" && git commit -q -m secret'
scenario passe  "docs/ versionné exprès"            eval 'ecrire docs/permis.md "x" && git commit -q -m permis'
scenario passe  "docs/modeles/ réinclus"            eval 'ecrire docs/modeles/m.md "x" && git commit -q -m modele'
scenario refuse "autre fichier de docs/"            eval 'ecrire docs/autre.md "x" && git commit -q -m autre'
scenario refuse "exclusion locale absente"          eval 'ecrire f.txt "x" && git commit -q -m f && mv .git/info/exclude .git/info/exclude.bak'
mv .git/info/exclude.bak .git/info/exclude 2>/dev/null || true

# Fusions créées par GitHub : le committer prend l'identité technique de GitHub.
cote() {  # cote <n> : une branche latérale propre, d'un commit, à fusionner dans main
    git checkout -q -b "cote$1" && ecrire "cote$1.txt" "côté $1" && git commit -q -m "côté $1" &&
        git checkout -q main
}
par_github() {  # par_github <adresse> <commande git…> : committer GitHub, à cette adresse
    local adresse="$1"
    shift
    GIT_COMMITTER_NAME=GitHub GIT_COMMITTER_EMAIL="$adresse" git "$@"
}
scenario passe  "fusion de GitHub"                  eval 'cote 1 && par_github noreply@github.com merge -q --no-ff cote1 -m "Merge pull request #1"'
scenario refuse "commit ordinaire validé par GitHub" eval 'ecrire g.txt "x" && par_github noreply@github.com commit -q -m g'
scenario refuse "fusion de GitHub, auteur étranger" eval 'cote 2 && GIT_AUTHOR_NAME=Autre par_github noreply@github.com merge -q --no-ff cote2 -m "Merge pull request #2"'
scenario refuse "fusion de GitHub, ligne fautive"   eval 'cote 3 && git merge -q --no-ff --no-commit cote3 >/dev/null 2>&1 && ecrire h.md "rédigé avec $NOM Code" && par_github noreply@github.com commit -q -m "Merge pull request #3"'
scenario refuse "fusion validée par GitHub, autre adresse" eval 'cote 4 && par_github github@example.invalid merge -q --no-ff cote4 -m "Merge pull request #4"'
scenario refuse "fusion à trois parents validée par GitHub" eval 'cote 5 && cote 6 && par_github noreply@github.com merge -q --no-ff cote5 cote6 -m "Merge pull requests #5 et #6" >/dev/null'
# Le nom de profil GitHub de TheMaxfly n'est admis qu'en auteur d'une fusion créée par GitHub.
scenario passe  "fusion de GitHub d'auteur MaxFlavigny" eval 'cote 7 && GIT_AUTHOR_NAME=MaxFlavigny par_github noreply@github.com merge -q --no-ff cote7 -m "Merge pull request #7"'
scenario refuse "commit ordinaire d'auteur MaxFlavigny" eval 'ecrire m.txt "x" && git commit -q -m m --author="MaxFlavigny <max@example.invalid>"'
scenario refuse "fusion locale d'auteur MaxFlavigny"  eval 'cote 8 && GIT_AUTHOR_NAME=MaxFlavigny git merge -q --no-ff cote8 -m "fusion locale"'

# Clés des fournisseurs. La logique (`controler_cles`, partagée) est éprouvée cas
# par cas côté pre-commit ; ici, la preuve que le pre-push la branche sur SES lignes :
# un refus par l'aspect, un par la valeur du poste (avec son message).
message() { # message <libellé> <motif attendu> <motif interdit> <commande…> : sortie du hook
    local libelle="$1" attendu="$2" interdit="$3" sortie
    shift 3
    sortie=$("$@" 2>&1)
    if grep -qE -- "$attendu" <<<"$sortie" && ! grep -qiE -- "$interdit" <<<"$sortie"; then
        echo "  ok    $libelle"
    else
        echo "  ÉCHEC $libelle"
        echecs=$((echecs + 1))
    fi
}
scenario refuse "clé Mistral factice dans un fichier suivi" eval 'ecrire cle_m.py "MISTRAL_API_KEY = \"$MISTRAL_FACTICE\"" && git commit -q -m cle_m'
scenario refuse "jeton Hugging Face du poste en clair" eval 'ecrire j_pp.txt "jeton : $JETON_POSTE" && git commit -q -m j_pp'
scenario refuse "chaîne d'aspect jeton Hugging Face" eval 'ecrire j_pp2.env "TOKEN=$ASPECT" && git commit -q -m j_pp2'
scenario refuse "aspect : clé de session de l'application" eval 'ecrire s_pp.env "APPLICATION_CLE_SESSION=$CLE_ACCES_FACTICE" && git commit -q -m s_pp'
scenario refuse "aspect : clé du catalogue de l'application" eval 'ecrire c_pp.env "APPLICATION_CLE_CATALOGUE=$CLE_ACCES_FACTICE" && git commit -q -m c_pp'
scenario refuse "aspect : clé des comptes de l'application" eval 'ecrire k_pp.env "APPLICATION_CLE_API_COMPTES=$CLE_ACCES_FACTICE" && git commit -q -m k_pp'
scenario refuse "aspect : clé de projet des traces" eval 'ecrire l_pp.py "cle = \"$TRACES_FACTICE\"" && git commit -q -m l_pp'
scenario refuse "aspect : DSN qui porte un mot de passe" eval 'ecrire d_pp.txt "postgresql://app_conseiller:$HORS_MOTIF_S@localhost:5432/apimanga" && git commit -q -m d_pp'
# Sans -a, grep tait la ligne qui porte un octet hors UTF-8 : la mention passerait.
scenario refuse "mention dans un texte non UTF-8" eval '
    export LC_ALL=C.UTF-8 && printf "caf\351 r\351dig\351 avec %s Code\n" "$NOM" >nu.txt &&
    git add nu.txt && git commit -q -m nu'
unset LC_ALL
# Les listes d'exceptions sont lues dans le commit poussé, pas dans l'arbre de travail.
scenario refuse "liste d'exceptions modifiée sans commit" eval '
    ecrire m3.py "import ${EDITEUR,,}" && git commit -q -m m3 &&
    printf "tech.txt\nm3.py\n" >.githooks/mentions-techniques'
scenario refuse "fragment des clés absent" eval '
    ecrire k10.txt "x" && git commit -q -m k10 && rm .githooks/cles-fournisseurs'
# (le reset de fin de scénario rend la liste et le fragment)
message "refus du push : fournisseur et fichier nommés, valeur jamais" \
    "clé Mistral du poste en clair dans v_m2\.txt" "$HORS_MOTIF_M" eval '
    export MISTRAL_API_KEY="$HORS_MOTIF_M" && ecrire v_m2.txt "note : $HORS_MOTIF_M" &&
    git commit -q -m v_m2 && git push -q origin main'
unset MISTRAL_API_KEY
git fetch -q origin && git reset -q --hard origin/main 2>/dev/null

# Les références : le nom d'une branche ou d'une étiquette, le message d'une étiquette
# annotée. La commande pousse elle-même.
pousser() {  # pousser <attendu : passe|refuse> <libellé> <commande…>
    local attendu="$1" libelle="$2" sortie
    shift 2
    if sortie=$("$@" 2>&1); then
        obtenu=passe
    elif grep -q "PUSH REFUSÉ" <<<"$sortie"; then
        obtenu=refuse
    else
        obtenu="erreur d'essai"
    fi
    if [ "$obtenu" = "$attendu" ]; then
        echo "  ok    $libelle ($obtenu)"
    else
        echo "  ÉCHEC $libelle : attendu $attendu, obtenu $obtenu"
        echecs=$((echecs + 1))
    fi
    git tag -l | xargs -r git tag -d >/dev/null
}
pousser refuse "branche au nom fautif" eval 'git push -q origin "HEAD:refs/heads/essai-${NOM,,}"'
pousser refuse "étiquette au nom fautif" eval 'git tag "v-${NOM,,}" && git push -q origin "v-${NOM,,}"'
pousser refuse "étiquette annotée au message fautif" eval '
    git tag -a t1 -m "étape rédigée avec $NOM Code" && git push -q origin t1'
pousser passe  "étiquette annotée propre" eval 'git tag -a t2 -m "étape livrée" && git push -q origin t2'

# --------------------------------------------------------------------------- #
# Hook pre-commit — sur un SECOND clone : le premier a besoin de commits fautifs
# pour éprouver le pre-push, que le pre-commit refuserait. Chaque scénario
# tente un VRAI commit et vérifie qu'il passe ou qu'il est refusé.
# --------------------------------------------------------------------------- #
git clone -q "$TRAVAIL/distant.git" "$TRAVAIL/clone2" 2>/dev/null
cd "$TRAVAIL/clone2" || exit 1
git config user.name TheMaxfly
git config user.email max@example.invalid
cp "$HOOKS/pre-commit" .githooks/pre-commit
printf 'secret.md\n/docs/*\n!/docs/modeles/\n' >.git/info/exclude
ln -sf ../../.githooks/pre-commit .git/hooks/pre-commit
git add .githooks && git commit -q -m "socle du pre-commit" 2>/dev/null &&
    git push -q origin HEAD:main 2>/dev/null
git branch -q -u origin/main

essai() {  # essai <attendu : passe|refuse> <libellé> <commande…>
    # Un refus ne compte que s'il vient du hook (son message) : un commit qui
    # échoue pour une autre raison (rien à valider…) est une erreur d'essai.
    local attendu="$1" libelle="$2" sortie
    shift 2
    if sortie=$("$@" 2>&1); then
        obtenu=passe
    elif grep -q "COMMIT REFUSÉ" <<<"$sortie"; then
        obtenu=refuse
    else
        obtenu="erreur d'essai"
    fi
    if [ "$obtenu" = "$attendu" ]; then
        echo "  ok    $libelle ($obtenu)"
    else
        echo "  ÉCHEC $libelle : attendu $attendu, obtenu $obtenu"
        echecs=$((echecs + 1))
    fi
    git reset -q --hard origin/main && git clean -fdq
}

echo "Essai du hook pre-commit"
essai passe  "commit ordinaire"                    eval 'ecrire pc_a.txt "bonjour" && git commit -q -m a'
essai refuse "nom de l'outil dans un fichier"      eval 'ecrire pc_c.md "rédigé avec $NOM Code" && git commit -q -m c'
essai passe  "nom de l'éditeur, fichier technique" eval 'ecrire tech.txt "from ${EDITEUR,,} import client" && git commit -q -m t'
essai refuse "nom de l'éditeur, fichier ordinaire" eval 'ecrire pc_d.py "import ${EDITEUR,,}" && git commit -q -m d'
essai refuse "marqueur d'auteur, fichier technique" eval 'ecrire tech.txt "$CO: quelqu un" && git commit -q -m t2'
essai refuse "fichier sous l'exclusion locale"     eval 'ecrire secret.md "x" && git commit -q -m s'
essai passe  "docs/ versionné exprès"              eval 'ecrire docs/permis.md "contenu du second essai" && git commit -q -m p'
essai refuse "autre fichier de docs/"              eval 'ecrire docs/autre.md "x" && git commit -q -m o'
essai refuse "jeton du poste en clair"             eval 'ecrire e.env "TOKEN=$(cat "$HOME/.cache/huggingface/token")" && git commit -q -m e'
essai refuse "chaîne d'aspect jeton"               eval 'ecrire f.env "TOKEN=$ASPECT" && git commit -q -m f'
# La ligne fautive est dans un commit NON POUSSÉ (posé sans le hook, comme le
# serait un commit d'avant son activation) ; l'amender avec un ajout propre
# doit être refusé — c'est le cas qu'un contrôle sur le seul écart à HEAD laisse
# passer.
essai refuse "amendement d'un commit fautif non poussé" eval '
    rm .git/hooks/pre-commit &&
    ecrire g.md "rédigé avec $NOM Code" && git commit -q -m g &&
    ln -sf ../../.githooks/pre-commit .git/hooks/pre-commit &&
    ecrire h.txt "propre" && git commit -q --amend -m "g et h"'
essai passe  "amendement d'un commit propre non poussé" eval '
    ecrire i.txt "propre" && git commit -q -m i &&
    ecrire j.txt "propre aussi" && git commit -q --amend -m "i et j"'
essai refuse "exclusion locale absente"            eval '
    mv .git/info/exclude .git/info/exclude.bak &&
    ecrire k.txt "x" && git commit -q -m k'
mv .git/info/exclude.bak .git/info/exclude 2>/dev/null || true

# Clés des fournisseurs.
essai refuse "clé Mistral factice dans un fichier suivi" eval 'ecrire pc_m.env "MISTRAL_API_KEY=$MISTRAL_FACTICE" && git commit -q -m m'
essai refuse "clé OpenAI factice dans un fichier suivi"  eval 'ecrire pc_o.py "cle = \"$OPENAI_FACTICE\"" && git commit -q -m o'
essai refuse "clé Mistral du poste (environnement), hors motif" eval '
    export MISTRAL_API_KEY="$HORS_MOTIF_M" && ecrire pc_vm.txt "note : $HORS_MOTIF_M" && git commit -q -m vm'
unset MISTRAL_API_KEY
# Le .env tel qu'on l'écrit : export, guillemets, commentaire en fin de ligne.
essai refuse "clé OpenAI du poste (.env ignoré), hors motif" eval '
    printf ".env\n" >.gitignore && git add .gitignore &&
    printf "export OPENAI_API_KEY=\"%s\"  # clé du poste\n" "$HORS_MOTIF_O" >.env &&
    ecrire pc_vo.txt "note : $HORS_MOTIF_O" && git commit -q -m vo'
essai passe  "clé factice dans un .env ignoré"     eval '
    printf ".env\n" >.gitignore && git add .gitignore &&
    printf "MISTRAL_API_KEY=%s\n" "$MISTRAL_FACTICE" >.env &&
    ecrire pc_x.txt "propre" && git commit -q -m x'
# Une variable vide ne compare rien, même quand le .env en porte une autre valeur.
essai passe  "variable vide : rien à comparer"     eval '
    export MISTRAL_API_KEY= && printf ".env\n" >.gitignore && git add .gitignore &&
    printf "MISTRAL_API_KEY=%s\nOPENAI_API_KEY=\n" "$HORS_MOTIF_M" >.env &&
    ecrire pc_y.txt "propre" && git commit -q -m y'
unset MISTRAL_API_KEY
rm -f .env # ignoré par git : git clean ne l'ôte pas
# Sans -a, grep tait la ligne qui porte un octet hors UTF-8 : la clé y passerait.
essai refuse "clé factice dans un texte non UTF-8"  eval '
    export LC_ALL=C.UTF-8 && printf "caf\351 cle : %s\n" "$OPENAI_FACTICE" >pc_l1.txt &&
    git add pc_l1.txt && git commit -q -m l1'
unset LC_ALL
# Les .env lus : la racine et deux niveaux sous elle, jamais .venv ; fin de ligne CRLF.
essai refuse "clé du poste dans le .env d'un module" eval '
    printf ".env\n" >.gitignore && git add .gitignore && mkdir -p mod &&
    printf "OPENAI_API_KEY=%s\n" "$HORS_MOTIF_O" >mod/.env &&
    ecrire pc_k4a.txt "note : $HORS_MOTIF_O" && git commit -q -m k4a'
essai refuse "clé du poste dans un .env à deux niveaux" eval '
    printf ".env\n" >.gitignore && git add .gitignore && mkdir -p a/b &&
    printf "OPENAI_API_KEY=%s\n" "$HORS_MOTIF_O" >a/b/.env &&
    ecrire pc_k4b.txt "note : $HORS_MOTIF_O" && git commit -q -m k4b'
essai passe  "un .env sous .venv n'est pas lu" eval '
    printf ".env\n.venv/\n" >.gitignore && git add .gitignore && mkdir -p .venv &&
    printf "OPENAI_API_KEY=%s\n" "$HORS_MOTIF_O" >.venv/.env &&
    ecrire pc_k4c.txt "note : $HORS_MOTIF_O" && git commit -q -m k4c'
essai refuse "fin de ligne CRLF dans le .env" eval '
    printf ".env\n" >.gitignore && git add .gitignore &&
    printf "MISTRAL_API_KEY=%s\r\n" "$HORS_MOTIF_M" >.env &&
    ecrire pc_k4d.txt "note : $HORS_MOTIF_M" && git commit -q -m k4d'
rm -rf .env mod a .venv # ignorés : git clean ne les ôte pas
# Les clés d'accès à l'API du modèle : par valeur, le trousseau découpé ; par aspect, sans
# exception ; une référence à une variable et une valeur courte passent.
essai refuse "clé de l'application du poste, hors motif" eval '
    printf ".env\n" >.gitignore && git add .gitignore && mkdir -p mod &&
    printf "APPLICATION_CLE_API=%s\n" "$HORS_MOTIF_A" >mod/.env &&
    ecrire pc_ka.txt "note : $HORS_MOTIF_A" && git commit -q -m ka'
essai refuse "secret du trousseau du poste, en second élément" eval '
    printf ".env\n" >.gitignore && git add .gitignore && mkdir -p mod &&
    printf "API_MODELE_CLES=banc:%s,application:%s\n" "$HORS_MOTIF_O" "$HORS_MOTIF_T" >mod/.env &&
    ecrire pc_kt.txt "note : $HORS_MOTIF_T" && git commit -q -m kt'
rm -rf mod # ignoré : git clean ne l'ôte pas
essai refuse "aspect : secret du trousseau en second élément" eval '
    ecrire pc_kt2.env "API_MODELE_CLES=a:court,application:$CLE_ACCES_FACTICE" && git commit -q -m kt2'
essai refuse "aspect : clé de l'application" eval '
    ecrire pc_ka2.env "APPLICATION_CLE_API=$CLE_ACCES_FACTICE" && git commit -q -m ka2'
essai passe  "référence à une variable, pas une valeur" eval '
    ecrire pc_kr.yml "APPLICATION_CLE_API: \${APPLICATION_CLE_API:-}" &&
    ecrire pc_kr2.yml "API_MODELE_CLES: \${API_MODELE_CLES:-}" && git commit -q -m kr'
essai passe  "valeur courte, jetable" eval '
    ecrire pc_kc.yml "APPLICATION_CLE_API: cle-jetable-essai" && git commit -q -m kc'
# Le mot de passe du canal d'alerte : la valeur de son fichier, avec et sans ses espaces, et
# une affectation littérale ; le chemin passe.
essai refuse "mot de passe du canal d'alerte du poste" eval '
    printf "13_monitorage/\n" >.gitignore && git add .gitignore && mkdir -p 13_monitorage/.secrets &&
    printf "abcd efgh ijkl mnop\n" >13_monitorage/.secrets/smtp_mot_de_passe &&
    ecrire pc_ks.txt "note : abcd efgh ijkl mnop" && git commit -q -m ks'
essai refuse "le même, sans ses espaces" eval '
    printf "13_monitorage/\n" >.gitignore && git add .gitignore && mkdir -p 13_monitorage/.secrets &&
    printf "abcd efgh ijkl mnop\n" >13_monitorage/.secrets/smtp_mot_de_passe &&
    ecrire pc_ks2.txt "note : abcdefghijklmnop" && git commit -q -m ks2'
rm -rf 13_monitorage # ignoré : git clean ne l'ôte pas
essai refuse "aspect : mot de passe du canal d'alerte en clair" eval '
    ecrire pc_ks3.yml "GF_SMTP_PASSWORD: $HORS_MOTIF_A" && git commit -q -m ks3'
essai passe  "le chemin du mot de passe, pas sa valeur" eval '
    ecrire pc_ks4.yml "GF_SMTP_PASSWORD__FILE: /run/secrets/smtp_mot_de_passe" && git commit -q -m ks4'
# La clé de session de l'application (E4, lot 1) : sa valeur dans le .env d'un module, et
# une affectation littérale ; une référence passe.
essai refuse "clé de session du poste, hors motif" eval '
    printf ".env\n" >.gitignore && git add .gitignore && mkdir -p mod &&
    printf "APPLICATION_CLE_SESSION=%s\n" "$HORS_MOTIF_S" >mod/.env &&
    ecrire pc_kss.txt "note : $HORS_MOTIF_S" && git commit -q -m kss'
rm -rf mod # ignoré : git clean ne l'ôte pas
essai refuse "aspect : clé de session" eval '
    ecrire pc_kss2.env "APPLICATION_CLE_SESSION=$CLE_ACCES_FACTICE" && git commit -q -m kss2'
essai passe  "référence à la clé de session" eval '
    ecrire pc_kss3.yml "APPLICATION_CLE_SESSION: \${APPLICATION_CLE_SESSION:-}" && git commit -q -m kss3'
# Les clés du catalogue (E4, lot 2a) : la clé de l'application dans le .env du 12, le
# trousseau de l'API data dans celui du 02 (découpé : une clé en second élément) ; par
# aspect ; une référence et la forme documentée entre chevrons passent.
essai refuse "clé du catalogue du poste, hors motif" eval '
    printf ".env\n" >.gitignore && git add .gitignore && mkdir -p mod &&
    printf "APPLICATION_CLE_CATALOGUE=%s\n" "$HORS_MOTIF_C" >mod/.env &&
    ecrire pc_kcat.txt "note : $HORS_MOTIF_C" && git commit -q -m kcat'
essai refuse "clé du trousseau de l'API data du poste, en second élément" eval '
    printf ".env\n" >.gitignore && git add .gitignore && mkdir -p mod &&
    printf "API_KEYS=app_backend:%s,conseiller:%s\n" "$HORS_MOTIF_O" "$HORS_MOTIF_D" >mod/.env &&
    ecrire pc_kdat.txt "note : $HORS_MOTIF_D" && git commit -q -m kdat'
rm -rf mod # ignoré : git clean ne l'ôte pas
essai refuse "aspect : clé du catalogue" eval '
    ecrire pc_kcat2.env "APPLICATION_CLE_CATALOGUE=$CLE_ACCES_FACTICE" && git commit -q -m kcat2'
essai refuse "aspect : trousseau de l'API data à deux entrées" eval '
    ecrire pc_kdat2.env "API_KEYS=app_backend:court,conseiller:$CLE_ACCES_FACTICE" && git commit -q -m kdat2'
essai passe  "références et forme documentée des clés du catalogue" eval '
    ecrire pc_kcat3.yml "APPLICATION_CLE_CATALOGUE: \${APPLICATION_CLE_CATALOGUE:-}" &&
    ecrire pc_kdat3.yml "API_KEYS: \${API_KEYS:-}" &&
    ecrire pc_kdat4.md "API_KEYS=conseiller:<clé-de-trente-deux-caractères-au-moins>" && git commit -q -m kdat3'
# La clé « comptes » de l'application (E4, lot 2b) : elle n'existe pas encore sur le
# poste ; le scénario « valeur du poste » en pose une factice dans le .env d'un module ;
# par aspect ; une référence et la forme entre chevrons passent.
essai refuse "clé des comptes du poste, hors motif" eval '
    printf ".env\n" >.gitignore && git add .gitignore && mkdir -p mod &&
    printf "APPLICATION_CLE_API_COMPTES=%s\n" "$HORS_MOTIF_K" >mod/.env &&
    ecrire pc_kcpt.txt "note : $HORS_MOTIF_K" && git commit -q -m kcpt'
rm -rf mod # ignoré : git clean ne l'ôte pas
essai refuse "aspect : clé des comptes" eval '
    ecrire pc_kcpt2.env "APPLICATION_CLE_API_COMPTES=$CLE_ACCES_FACTICE" && git commit -q -m kcpt2'
essai passe  "référence et forme documentée de la clé des comptes" eval '
    ecrire pc_kcpt3.yml "APPLICATION_CLE_API_COMPTES: \${APPLICATION_CLE_API_COMPTES:-}" &&
    ecrire pc_kcpt4.md "APPLICATION_CLE_API_COMPTES=<clé-de-trente-deux-caractères-au-moins>" &&
    git commit -q -m kcpt3'
# Le secret de la clé de projet des traces (E3, étape 7) : il n'existe pas encore sur le
# poste ; ses deux noms, chacun dans le .env d'un module (le serveur Langfuse, puis le SDK) ;
# par aspect (« sk-lf- », une affectation littérale) ; une référence, un fichier d'exemple
# vide, la forme entre chevrons et l'exemple court de la documentation passent.
essai refuse "clé de projet des traces du poste (serveur), hors motif" eval '
    printf ".env\n" >.gitignore && git add .gitignore && mkdir -p mod/traces &&
    printf "LANGFUSE_INIT_PROJECT_SECRET_KEY=%s\n" "$HORS_MOTIF_L" >mod/traces/.env &&
    ecrire pc_ltr1.txt "note : $HORS_MOTIF_L" && git commit -q -m ltr1'
rm -rf mod # ignoré : git clean ne l'ôte pas
essai refuse "clé de projet des traces du poste (client), hors motif" eval '
    printf ".env\n" >.gitignore && git add .gitignore && mkdir -p mod &&
    printf "LANGFUSE_SECRET_KEY=%s\n" "$HORS_MOTIF_L" >mod/.env &&
    ecrire pc_ltr2.txt "note : $HORS_MOTIF_L" && git commit -q -m ltr2'
rm -rf mod # ignoré : git clean ne l'ôte pas
essai refuse "aspect : clé de projet des traces (sk-lf-)" eval '
    ecrire pc_ltr3.py "cle = \"$TRACES_FACTICE\"" && git commit -q -m ltr3'
essai refuse "aspect : affectation littérale au nom du serveur" eval '
    ecrire pc_ltr4.env "LANGFUSE_INIT_PROJECT_SECRET_KEY=$CLE_ACCES_FACTICE" && git commit -q -m ltr4'
essai refuse "aspect : affectation littérale au nom du client" eval '
    ecrire pc_ltr5.yml "LANGFUSE_SECRET_KEY: \"$CLE_ACCES_FACTICE\"" && git commit -q -m ltr5'
# Les écritures ordinaires du module qui tracera : un nom de constante, une valeur factice
# courte (moins de 32 caractères).
essai passe  "constante et valeur factice courte au nom du client" eval '
    ecrire pc_ltr10.py "env = {\"LANGFUSE_SECRET_KEY\": CLE_FOURNISSEUR,}" &&
    ecrire pc_ltr11.yml "LANGFUSE_SECRET_KEY: cle-factice-de-l-essai" && git commit -q -m ltr10'
essai passe  "références et formes documentées de la clé de projet des traces" eval '
    ecrire pc_ltr6.yml "LANGFUSE_INIT_PROJECT_SECRET_KEY: \${LANGFUSE_INIT_PROJECT_SECRET_KEY:?absent}" &&
    ecrire pc_ltr7.example "LANGFUSE_INIT_PROJECT_SECRET_KEY=" &&
    ecrire pc_ltr8.md "LANGFUSE_SECRET_KEY=<sk-lf-…, trente-deux caractères au moins>
exemple de la documentation : sk-lf-1234567890
cle = os.environ[\"LANGFUSE_SECRET_KEY\"]" && git commit -q -m ltr6'
# Le mot de passe du rôle de connexion : sa valeur dans le fichier de mots de passe de
# PostgreSQL du poste (ici celui du HOME jetable, puis PGPASSFILE), lignes du rôle seules ;
# une ligne recopiée ; la forme documentée passe.
essai refuse "mot de passe du rôle de connexion du poste (~/.pgpass)" eval '
    printf "localhost:5432:apimanga_preprod:%s:%s\n" "$ROLE_PG" "$MDP_ROLE" >"$HOME/.pgpass" &&
    ecrire pc_kr1.txt "note : $MDP_ROLE" && git commit -q -m kr1'
essai passe  "le mot de passe d'un autre rôle n'est pas lu" eval '
    printf "localhost:5432:apimanga:autre_role:%s\n" "$MDP_ROLE" >"$HOME/.pgpass" &&
    ecrire pc_kr2.txt "note : $MDP_ROLE" && git commit -q -m kr2'
essai refuse "mot de passe du rôle, fichier désigné par PGPASSFILE, deux-points échappé" eval '
    printf "*:*:*:%s:%s\\:suite\n" "$ROLE_PG" "$MDP_ROLE" >"$TRAVAIL/pgpass_designe" &&
    export PGPASSFILE="$TRAVAIL/pgpass_designe" &&
    ecrire pc_kr3.txt "note : $MDP_ROLE:suite" && git commit -q -m kr3'
unset PGPASSFILE
rm -f "$HOME/.pgpass"
essai refuse "aspect : ligne de mots de passe du rôle recopiée" eval '
    ecrire pc_kr4.txt "localhost:5432:apimanga:app_conseiller:$HORS_MOTIF_S" && git commit -q -m kr4'
essai passe  "forme documentée de la ligne, sans valeur" eval '
    ecrire pc_kr5.md "localhost:5432:apimanga_preprod:app_conseiller:<mot de passe>" && git commit -q -m kr5'
# Un DSN qui porte un mot de passe : la forme d'adresse ; sans mot de passe, ou avec une
# référence, il passe.
essai refuse "aspect : DSN qui porte un mot de passe" eval '
    ecrire pc_kd1.py "DSN = \"postgresql://postgres:$HORS_MOTIF_S@127.0.0.1:5432/apimanga\"" && git commit -q -m kd1'
essai passe  "DSN sans mot de passe, ou par référence" eval '
    ecrire pc_kd2.md "postgresql://postgres@localhost:5432/apimanga_preprod
postgresql://app_conseiller:\${MOT_DE_PASSE}@db:5432/x
postgresql://app_conseiller:<mot de passe>@hote:5432/base" && git commit -q -m kd2'
essai refuse "mention dans un texte non UTF-8" eval '
    export LC_ALL=C.UTF-8 && printf "caf\351 r\351dig\351 avec %s Code\n" "$NOM" >pc_nu.txt &&
    git add pc_nu.txt && git commit -q -m nu'
unset LC_ALL
# La liste d'exceptions est lue dans l'index : modifiée sans être indexée, elle ne
# compte pas.
essai refuse "liste d'exceptions modifiée sans l'indexer" eval '
    printf "tech.txt\npc_m3.py\n" >.githooks/mentions-techniques &&
    ecrire pc_m3.py "import ${EDITEUR,,}" && git commit -q -m m3'
essai refuse "fragment des clés absent" eval '
    rm .githooks/cles-fournisseurs && ecrire pc_k10.txt "x" && git commit -q -m k10'
# Les valeurs du poste ne passent jamais en argument d'une commande (visible dans la
# liste des processus) : un grep espion, en tête du PATH, consigne ses arguments.
VRAI_GREP="$(command -v grep)"
mkdir -p "$TRAVAIL/espion"
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >>"%s"\nexec "%s" "$@"\n' \
    "$TRAVAIL/arguments.log" "$VRAI_GREP" >"$TRAVAIL/espion/grep"
chmod +x "$TRAVAIL/espion/grep"
CHEMIN_AVANT="$PATH"
essai refuse "valeurs du poste lues, refusées" eval '
    export PATH="$TRAVAIL/espion:$PATH" MISTRAL_API_KEY="$HORS_MOTIF_M" &&
    ecrire pc_k11.txt "note : $HORS_MOTIF_M et $JETON_POSTE" && git commit -q -m k11'
export PATH="$CHEMIN_AVANT"
unset MISTRAL_API_KEY
if [ -s "$TRAVAIL/arguments.log" ] && ! "$VRAI_GREP" -qF \
    -f <(printf '%s\n%s\n' "$HORS_MOTIF_M" "$JETON_POSTE") "$TRAVAIL/arguments.log"; then
    echo "  ok    valeurs du poste jamais en argument de grep"
else
    echo "  ÉCHEC valeurs du poste jamais en argument de grep"
    echecs=$((echecs + 1))
fi
# Les formes courtes et les lectures de variable ne sont pas des clés.
essai passe  "exemples courts et lectures de variable" eval '
    ecrire pc_z.py "MISTRAL_API_KEY=changeme
cle = os.environ[\"MISTRAL_API_KEY\"]
exemple = \"sk-admin...def\"
faux = \"sk-proj-SECRET-NE-DOIT-PAS-FUIR\"" && git commit -q -m z'
message "variable absente : aucun refus, aucun message" "contrôles passés" "mistral|openai" eval '
    ecrire pc_w.txt "texte ordinaire" && git commit -q -m w'
git reset -q --hard origin/main && git clean -fdq
message "refus du commit : fournisseur et fichier nommés, valeur jamais" \
    "clé OpenAI du poste en clair dans pc_vo2\.txt" "$HORS_MOTIF_O" eval '
    export OPENAI_API_KEY="$HORS_MOTIF_O" && ecrire pc_vo2.txt "note : $HORS_MOTIF_O" &&
    git commit -q -m vo2'
unset OPENAI_API_KEY
git reset -q --hard origin/main && git clean -fdq
message "refus par l'aspect « sk-lf- » seul : celui des traces, pas celui d'OpenAI" \
    "chaîne d'aspect clé de projet des traces dans pc_ltr12\.py" "OpenAI" eval '
    ecrire pc_ltr12.py "cle = \"$TRACES_FACTICE\"" && git commit -q -m ltr12'
git reset -q --hard origin/main && git clean -fdq
message "refus du commit : clé de projet des traces nommée, valeur jamais" \
    "clé de projet des traces du poste en clair dans pc_ltr9\.txt" "$HORS_MOTIF_L" eval '
    export LANGFUSE_SECRET_KEY="$HORS_MOTIF_L" && ecrire pc_ltr9.txt "note : $HORS_MOTIF_L" &&
    git commit -q -m ltr9'
unset LANGFUSE_SECRET_KEY
git reset -q --hard origin/main && git clean -fdq

# --------------------------------------------------------------------------- #
# Le titre et le corps d'une demande de fusion : .githooks/controler-texte
# --------------------------------------------------------------------------- #
echo "Essai du contrôle des textes (demandes de fusion)"
texte() {  # texte <attendu : passe|refuse> <libellé> <texte>
    if printf '%s\n' "$3" | bash "$HOOKS/controler-texte" essai 2>/dev/null; then
        obtenu=passe
    else
        obtenu=refuse
    fi
    if [ "$obtenu" = "$1" ]; then
        echo "  ok    $2 ($obtenu)"
    else
        echo "  ÉCHEC $2 : attendu $1, obtenu $obtenu"
        echecs=$((echecs + 1))
    fi
}
texte refuse "titre qui nomme l'outil" "chore(git): fusionner, rédigé avec $NOM Code"
texte refuse "co-auteur dans le corps" "$(printf 'chore(git): fusionner\n\n%s: x <y@z>' "$CO")"
texte refuse "nom de l'éditeur, texte non UTF-8" "$(printf 'caf\351 %s' "$EDITEUR")"
texte passe  "titre et corps ordinaires" "$(printf 'chore(git): fusionner b dans develop\n\n- abc1234 test: x')"

if [ "$echecs" -gt 0 ]; then
    echo "$echecs scénario(s) en échec"
    exit 1
fi
echo "Tous les scénarios tiennent."
