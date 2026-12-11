#!/usr/bin/env bash
#
# ============================================================================
#  Ciné — installation neuve, idempotente (Ubuntu 22.04 / 24.04, LXC ou VM)
#
#  Usage (en root, dans le conteneur) :
#      bash -c "$(wget -qLO - https://raw.githubusercontent.com/SuperNon0/Biblioth-que-de-filme/main/install.sh)"
#  ou, depuis un dépôt déjà cloné :
#      sudo bash install.sh
#
#  Options :
#      --panel-port PORT       Port HTTP du site        (défaut : 8080)
#      --admin-email MAIL      E-mail du premier compte (celui d'Authentik)
#      --branche NOM           Branche à cloner         (défaut : main)
#      -h, --help              Affiche cette aide
#
#  Modèle du panel de la Passerelle : /opt/cinetheque EST le dépôt git, au
#  compte « cinetheque » ; l'agent du panel y fait les mises à jour. Les
#  données sont dans /opt/cinetheque/data (hors git), config.json et .env
#  dans /etc/cinetheque. Le site se publie derrière la passerelle Authentik
#  (pas de mot de passe propre au site) : mets PASSERELLE_CLE dans le .env.
#
#  Réexécutable sans écraser la config ni les données existantes.
#  Une installation d'avant le panel (copie dans /opt/cinetheque depuis
#  /opt/cinetheque-src) se convertit avec scripts/passer-au-panel.sh.
# ============================================================================
set -euo pipefail

APP=cinetheque
APP_HOME=/opt/$APP
DATA_DIR=$APP_HOME/data
ETC_DIR=/etc/$APP
DEPOT=https://github.com/SuperNon0/Biblioth-que-de-filme.git

PANEL_PORT=8080
ADMIN_EMAIL=""
BRANCHE=main

log()  { echo -e "\033[1;36m[install]\033[0m $*"; }
fail() { echo -e "\033[1;31m[erreur]\033[0m $*" >&2; exit 1; }
usage() { sed -n '3,25p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,2\}//'; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        --panel-port)     PANEL_PORT=$2; shift 2 ;;
        --admin-email)    ADMIN_EMAIL=$2; shift 2 ;;
        --branche)        BRANCHE=$2; shift 2 ;;
        -h|--help)        usage; exit 0 ;;
        *)                fail "Option inconnue : $1 (voir --help)" ;;
    esac
done

[[ $EUID -eq 0 ]] || fail "Lance ce script en root (sudo)."

# --- 1. dépendances (apt : Python 3 + Flask + waitress) ----------------------
log "Installation des dépendances (python3, flask, waitress, git)…"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-flask python3-waitress git >/dev/null

# --- 2. utilisateur dédié non-root ------------------------------------------
if ! id "$APP" &>/dev/null; then
    log "Création de l'utilisateur système « $APP »…"
    useradd --system --home "$APP_HOME" --shell /usr/sbin/nologin "$APP"
fi

# --- 3. le dépôt git, directement dans /opt/cinetheque ------------------------
if [[ -d "$APP_HOME/.git" ]]; then
    log "Dépôt déjà en place dans $APP_HOME (les mises à jour passent par le panel)."
elif [[ -e "$APP_HOME/panel" ]]; then
    fail "$APP_HOME contient une installation d'avant le panel : lance plutôt scripts/passer-au-panel.sh."
else
    log "Clonage du dépôt (branche $BRANCHE) dans $APP_HOME…"
    TMP=$(mktemp -d /opt/.cinetheque-neuf-XXXX)
    git clone --quiet --branch "$BRANCHE" "$DEPOT" "$TMP/depot"
    if [[ -d "$APP_HOME/data" ]]; then mv "$APP_HOME/data" "$TMP/depot/data"; fi
    rmdir "$APP_HOME" 2>/dev/null || true
    mv "$TMP/depot" "$APP_HOME"
    rmdir "$TMP"
fi
mkdir -p "$DATA_DIR/posters" "$ETC_DIR"

# --- 4. config (générée une seule fois, préservée ensuite) ------------------
CONFIG="$ETC_DIR/config.json"
if [[ ! -f "$CONFIG" ]]; then
    log "Génération de la configuration initiale…"
    SECRET=$(python3 -c "import os; print(os.urandom(24).hex())")
    cat > "$CONFIG" <<FIN
{
  "secret_key": "$SECRET",
  "bind": "0.0.0.0",
  "panel_port": $PANEL_PORT,
  "data_dir": "$DATA_DIR",
  "db_file": "$DATA_DIR/library.db",
  "posters_dir": "$DATA_DIR/posters",
  "panel_service_name": "$APP-panel",
  "superadmin_email": "$ADMIN_EMAIL"
}
FIN
else
    log "Configuration existante conservée ($CONFIG)."
fi

# --- 4 bis. .env de la passerelle (créé une fois, jamais écrasé) ------------
ENV_FILE="$ETC_DIR/.env"
if [[ ! -f "$ENV_FILE" ]]; then
    log "Création de $ENV_FILE (à compléter : PASSERELLE_CLE, depuis le hub)…"
    cp "$APP_HOME/.env.example" "$ENV_FILE"
fi
# L'adresse du site sert au connecteur Claude et à l'interface commune.
grep -q '^PASSERELLE_URL_SITE=' "$ENV_FILE" \
    || echo 'PASSERELLE_URL_SITE=https://cine.super-nono.cc' >> "$ENV_FILE"

# --- 5. droits ---------------------------------------------------------------
# Le code appartient au compte du site : l'agent du panel fait git et les
# mises à jour sous ce compte. config.json et .env restent à root (lecture
# seule pour le service).
chown -R "$APP:$APP" "$APP_HOME"
chown root:"$APP" "$ETC_DIR" "$CONFIG" "$ENV_FILE"
chmod 750 "$ETC_DIR"
chmod 640 "$CONFIG" "$ENV_FILE"
# Plus de règle sudo : la mise à jour maison a disparu (c'est l'agent).
rm -f "/etc/sudoers.d/$APP"

# --- 6. service systemd -----------------------------------------------------
log "Installation du service systemd…"
cp "$APP_HOME/systemd/$APP-panel.service" /etc/systemd/system/$APP-panel.service
systemctl daemon-reload
systemctl enable $APP-panel.service >/dev/null
systemctl restart $APP-panel.service

# --- fin --------------------------------------------------------------------
IP=$(hostname -I | awk '{print $1}')
log "Ciné est installé et démarré (http://$IP:$PANEL_PORT, réservé à la passerelle)."
echo   "   → Mets PASSERELLE_CLE (hub → Brancher un projet) dans $ENV_FILE,"
echo   "     puis : systemctl restart $APP-panel"
echo   "   → Ajoute le site dans le hub (sous-domaine cine, cible $IP:$PANEL_PORT)"
echo   "     et installe l'agent du panel dans ce conteneur."
echo   "   → La clé TMDB se met ensuite dans Paramètres → TMDB."
