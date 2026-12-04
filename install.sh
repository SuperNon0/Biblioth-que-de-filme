#!/usr/bin/env bash
#
# ============================================================================
#  cinéthèque — installation idempotente (Ubuntu 22.04 / 24.04, LXC ou VM)
#
#  Usage :
#      git clone https://github.com/SuperNon0/Biblioth-que-de-filme.git /opt/cinetheque-src
#      sudo bash /opt/cinetheque-src/install.sh
#
#  Options :
#      --panel-port PORT       Port HTTP du site        (défaut : 8080)
#      --admin-email MAIL      E-mail du premier super-admin (celui d'Authentik)
#      --tmdb-key CLE          Clé API TMDB             (défaut : vide, à mettre dans Paramètres)
#      -h, --help              Affiche cette aide
#
#  Le site se publie derrière la passerelle Authentik (pas de mot de passe
#  propre au site) : mets PASSERELLE_CLE dans /etc/cinetheque/.env.
#
#  Réexécutable sans écraser la config ni les données existantes.
# ============================================================================
set -euo pipefail

APP=cinetheque
APP_HOME=/opt/$APP
PANEL_DIR=$APP_HOME/panel
SCRIPTS_DIR=$APP_HOME/scripts
DATA_DIR=$APP_HOME/data
ETC_DIR=/etc/$APP
SRC_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

PANEL_PORT=8080
ADMIN_EMAIL=""
TMDB_KEY=""

log()  { echo -e "\033[1;36m[install]\033[0m $*"; }
fail() { echo -e "\033[1;31m[erreur]\033[0m $*" >&2; exit 1; }
usage() { sed -n '3,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,2\}//'; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        --panel-port)     PANEL_PORT=$2; shift 2 ;;
        --admin-email)    ADMIN_EMAIL=$2; shift 2 ;;
        --tmdb-key)       TMDB_KEY=$2; shift 2 ;;
        -h|--help)        usage; exit 0 ;;
        *)                fail "Option inconnue : $1 (voir --help)" ;;
    esac
done

[[ $EUID -eq 0 ]] || fail "Lance ce script en root (sudo)."

# --- 1. dépendances (apt : Python 3 + Flask + waitress) ----------------------
# python3-waitress : serveur web de production (à la place du serveur de
# développement de Flask). Via apt pour rester sans pip.
log "Installation des dépendances (python3, flask, waitress)…"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-flask python3-waitress git >/dev/null

# --- 2. utilisateur dédié non-root ------------------------------------------
if ! id "$APP" &>/dev/null; then
    log "Création de l'utilisateur système « $APP »…"
    useradd --system --home "$APP_HOME" --shell /usr/sbin/nologin "$APP"
fi

# --- 3. arborescence + copie des fichiers -----------------------------------
log "Mise en place des fichiers dans $APP_HOME…"
mkdir -p "$PANEL_DIR" "$SCRIPTS_DIR" "$DATA_DIR" "$DATA_DIR/posters" "$ETC_DIR"
cp -a "$SRC_DIR/panel/." "$PANEL_DIR/"
cp -a "$SRC_DIR/scripts/." "$SCRIPTS_DIR/"
chmod +x "$SCRIPTS_DIR"/*.sh

# --- 4. config (générée une seule fois, préservée ensuite) ------------------
CONFIG="$ETC_DIR/config.json"
if [[ ! -f "$CONFIG" ]]; then
    log "Génération de la configuration initiale…"
    SECRET=$(python3 -c "import os; print(os.urandom(24).hex())")
    cat > "$CONFIG" <<EOF
{
  "secret_key": "$SECRET",
  "bind": "0.0.0.0",
  "panel_port": $PANEL_PORT,
  "data_dir": "$DATA_DIR",
  "db_file": "$DATA_DIR/library.db",
  "posters_dir": "$DATA_DIR/posters",
  "source_dir": "$SRC_DIR",
  "panel_service_name": "$APP-panel",
  "tmdb_api_key": "$TMDB_KEY",
  "tmdb_language": "fr-FR",
  "tmdb_region": "FR",
  "superadmin_email": "$ADMIN_EMAIL"
}
EOF
    chmod 640 "$CONFIG"
else
    log "Configuration existante conservée ($CONFIG)."
fi

# --- 4 bis. .env de la passerelle (créé une fois, jamais écrasé) ------------
ENV_FILE="$ETC_DIR/.env"
if [[ ! -f "$ENV_FILE" ]]; then
    log "Création de $ENV_FILE (à compléter : PASSERELLE_CLE, depuis le hub)…"
    cp "$SRC_DIR/.env.example" "$ENV_FILE"
fi

# --- 5. droits ---------------------------------------------------------------
# Le service tourne non-root et n'écrit que dans ses données. Code et scripts
# restent à root : maître de /opt/cinetheque, le compte du site pouvait
# remplacer scripts/update-panel.sh… que sudo l'autorise à lancer en root.
chown root:root "$APP_HOME"; chmod 755 "$APP_HOME"
chown -R root:root "$PANEL_DIR" "$SCRIPTS_DIR"
chmod -R go-w "$PANEL_DIR" "$SCRIPTS_DIR"; chmod +x "$SCRIPTS_DIR"/*.sh
chown -R "$APP:$APP" "$DATA_DIR"
chown root:"$APP" "$CONFIG" "$ENV_FILE"; chmod 640 "$CONFIG" "$ENV_FILE"
# Bytecode précompilé : le service ne peut plus écrire ses __pycache__.
python3 -m compileall -q "$PANEL_DIR" >/dev/null || true

# --- 6. service systemd -----------------------------------------------------
log "Installation du service systemd…"
cp "$SRC_DIR/systemd/$APP-panel.service" /etc/systemd/system/$APP-panel.service
systemctl daemon-reload
systemctl enable --now $APP-panel.service

# --- 7. sudoers minimal (mise à jour auto-remplaçante) ----------------------
cat > /etc/sudoers.d/$APP <<EOF
$APP ALL=(root) NOPASSWD: $SCRIPTS_DIR/update-panel.sh
EOF
chmod 440 /etc/sudoers.d/$APP

# --- fin --------------------------------------------------------------------
IP=$(hostname -I | awk '{print $1}')
log "✅ cinéthèque installé et démarré (http://$IP:$PANEL_PORT, réservé à la passerelle)."
echo   "   → Mets PASSERELLE_CLE (hub → Brancher un projet) dans $ENV_FILE,"
echo   "     puis : systemctl restart $APP-panel"
echo   "   → Ajoute le site dans le hub (sous-domaine cine, cible $IP:$PANEL_PORT)."
echo   "   → La clé TMDB se met ensuite dans Paramètres."
