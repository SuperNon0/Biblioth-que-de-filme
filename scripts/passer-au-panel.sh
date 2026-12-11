#!/usr/bin/env bash
#
# ============================================================================
#  Ciné — passer l'installation actuelle au modèle du panel de la Passerelle.
#
#  À lancer UNE fois, en root, dans le conteneur de Ciné :
#      sudo bash passer-au-panel.sh
#  Branche à cloner (défaut : main) :
#      sudo BRANCHE=panel-passerelle bash passer-au-panel.sh
#
#  Avant : le dépôt dans /opt/cinetheque-src, une COPIE de panel/ et scripts/
#  dans /opt/cinetheque (code à root), données dans /opt/cinetheque/data.
#  Après : /opt/cinetheque EST le dépôt git (compte cinetheque), données au
#  même endroit (/opt/cinetheque/data, hors git), service au même nom.
#
#  1. arrête le service ;
#  2. sauvegarde complète des données : /root/cine-avant-panel-<date>.tar.gz ;
#  3. clone le dépôt dans un dossier neuf ;
#  4. y déplace data/ ;
#  5. range l'ancien dossier en /opt/cinetheque.avant-panel, met le neuf à sa place ;
#  6. chown -R cinetheque:cinetheque /opt/cinetheque ;
#  7. remet l'unité systemd (même nom) ;
#  8. retire l'ancienne règle sudoers de mise à jour ;
#  9. redémarre et vérifie /sante.
#
#  S'arrête au premier problème et remet l'ancien dossier en place.
#  Relançable : une installation déjà passée au panel est reconnue.
#  Ne touche jamais à /etc/cinetheque (.env, config.json) et ne supprime ni
#  /opt/cinetheque-src ni /opt/cinetheque.avant-panel.
# ============================================================================
set -Eeuo pipefail

APP=cinetheque
SERVICE=$APP-panel
APP_HOME=/opt/$APP
ANCIEN=/opt/$APP.avant-panel
DEPOT=${DEPOT:-https://github.com/SuperNon0/Biblioth-que-de-filme.git}
BRANCHE=${BRANCHE:-main}
PORT=${PORT:-}
DATE=$(date +%Y%m%d-%H%M%S)
ARCHIVE=/root/cine-avant-panel-$DATE.tar.gz
NEUF=""
ETAPE="début"
BASCULE=0          # 1 : l'ancien dossier a été rangé, le neuf est en place

log()  { echo -e "\033[1;36m[panel]\033[0m $*"; }
ok()   { echo -e "\033[1;32m[ok]\033[0m $*"; }
fail() { echo -e "\033[1;31m[erreur]\033[0m $*" >&2; exit 1; }

# ---------------------------------------------------------------- retour arrière
remettre() {
    local code=$?
    trap - ERR EXIT
    [[ $code -eq 0 ]] && return 0
    echo -e "\033[1;31m[erreur]\033[0m Problème à l'étape « $ETAPE ». Je remets l'ancienne installation." >&2
    # La nouvelle version a peut-être démarré : on l'arrête avant de remettre l'ancienne.
    systemctl stop "$SERVICE" 2>/dev/null || true
    if [[ $BASCULE -eq 1 && -d "$ANCIEN" ]]; then
        # Les données sont dans le dossier neuf : elles reviennent dans l'ancien.
        if [[ -d "$APP_HOME/data" && ! -e "$ANCIEN/data" ]]; then mv "$APP_HOME/data" "$ANCIEN/data"; fi
        rm -rf "$APP_HOME.echec-$DATE"
        mv "$APP_HOME" "$APP_HOME.echec-$DATE" 2>/dev/null || true
        mv "$ANCIEN" "$APP_HOME"
        if [[ -f /root/cinetheque-panel.service.avant-panel-$DATE ]]; then
            cp /root/cinetheque-panel.service.avant-panel-$DATE /etc/systemd/system/$SERVICE.service
        fi
        if [[ -f /root/sudoers-cinetheque.avant-panel-$DATE ]]; then
            install -m 440 /root/sudoers-cinetheque.avant-panel-$DATE /etc/sudoers.d/$APP
        fi
        systemctl daemon-reload || true
    elif [[ -n "$NEUF" && -d "$NEUF/depot/data" && ! -e "$APP_HOME/data" ]]; then
        mv "$NEUF/depot/data" "$APP_HOME/data"
    fi
    [[ -n "$NEUF" ]] && rm -rf "$NEUF"
    systemctl start "$SERVICE" || true
    echo "  L'ancienne installation est revenue. Sauvegarde des données : ${ARCHIVE}" >&2
    echo "  (si l'archive existe). Rien n'a été effacé." >&2
    exit "$code"
}
trap remettre ERR EXIT

[[ $EUID -eq 0 ]] || fail "Lance ce script en root (sudo)."
command -v git >/dev/null || { log "Installation de git…"; apt-get install -y -qq git >/dev/null; }
id "$APP" &>/dev/null || fail "Le compte « $APP » n'existe pas : ce n'est pas une installation de Ciné."

# Port d'écoute (config.json), pour la vérification de /sante.
if [[ -z "$PORT" ]]; then
    PORT=$(python3 -c "import json; print(json.load(open('/etc/cinetheque/config.json')).get('panel_port', 8080))" 2>/dev/null || echo 8080)
fi

sante() {
    local i
    for i in $(seq 1 30); do
        if curl -fsS --max-time 3 "http://127.0.0.1:$PORT/sante" 2>/dev/null | grep -q ok; then return 0; fi
        sleep 2
    done
    return 1
}

# ---------------------------------------------------------------- déjà fait ?
if [[ -d "$APP_HOME/.git" ]]; then
    ETAPE="vérification d'une installation déjà passée au panel"
    log "$APP_HOME est déjà le dépôt git : je vérifie seulement le service."
    chown -R "$APP:$APP" "$APP_HOME"
    cp "$APP_HOME/systemd/$SERVICE.service" /etc/systemd/system/$SERVICE.service
    rm -f /etc/sudoers.d/$APP
    systemctl daemon-reload
    systemctl restart "$SERVICE"
    sante || fail "Le site ne répond pas sur /sante (journalctl -u $SERVICE)."
    ok "Rien à changer : Ciné tourne déjà depuis son dépôt."
    trap - ERR EXIT
    exit 0
fi
[[ -d "$APP_HOME/panel" ]] || fail "$APP_HOME/panel introuvable : pas d'installation de Ciné à convertir."
[[ -e "$ANCIEN" ]] && fail "$ANCIEN existe déjà (un essai précédent ?). Regarde ce qu'il contient, renomme-le, puis relance."

# ---------------------------------------------------------------- 1. arrêt
ETAPE="arrêt du service"
log "Arrêt du service $SERVICE…"
systemctl stop "$SERVICE" || true

# ---------------------------------------------------------------- 2. sauvegarde
ETAPE="sauvegarde des données"
mkdir -p "$APP_HOME/data"
log "Sauvegarde complète des données dans $ARCHIVE…"
tar -czf "$ARCHIVE" -C "$APP_HOME" data
chmod 600 "$ARCHIVE"
tar -tzf "$ARCHIVE" >/dev/null
ok "Sauvegarde faite ($(du -h "$ARCHIVE" | cut -f1))."

# ---------------------------------------------------------------- 3. clone
ETAPE="clonage du dépôt"
NEUF=$(mktemp -d /opt/.cinetheque-neuf-XXXX)
log "Clonage de $DEPOT (branche $BRANCHE)…"
git clone --quiet --branch "$BRANCHE" "$DEPOT" "$NEUF/depot"
[[ -f "$NEUF/depot/passerelle.json" && -f "$NEUF/depot/panel/app.py" ]] \
    || fail "La branche $BRANCHE n'est pas au modèle du panel (passerelle.json manquant)."
[[ ! -e "$NEUF/depot/data" ]] || fail "Le dépôt cloné contient déjà un dossier data/ : refusé."

# ---------------------------------------------------------------- 4. données
ETAPE="déplacement des données"
log "Déplacement de data/ dans le dépôt…"
mv "$APP_HOME/data" "$NEUF/depot/data"

# ---------------------------------------------------------------- 5. bascule
ETAPE="bascule des dossiers"
[[ -f /etc/systemd/system/$SERVICE.service ]] \
    && cp /etc/systemd/system/$SERVICE.service /root/cinetheque-panel.service.avant-panel-$DATE
[[ -f /etc/sudoers.d/$APP ]] && cp /etc/sudoers.d/$APP /root/sudoers-cinetheque.avant-panel-$DATE
mv "$APP_HOME" "$ANCIEN"
BASCULE=1
mv "$NEUF/depot" "$APP_HOME"
rmdir "$NEUF"; NEUF=""

# ---------------------------------------------------------------- 6. droits
ETAPE="droits du dossier"
chown -R "$APP:$APP" "$APP_HOME"

# ---------------------------------------------------------------- 7. systemd
ETAPE="unité systemd"
cp "$APP_HOME/systemd/$SERVICE.service" /etc/systemd/system/$SERVICE.service
systemctl daemon-reload
systemctl enable "$SERVICE" >/dev/null

# ---------------------------------------------------------------- 8. sudoers
ETAPE="ancienne règle sudoers"
rm -f /etc/sudoers.d/$APP

# ---------------------------------------------------------------- 9. démarrage
ETAPE="démarrage et /sante"
log "Démarrage de Ciné…"
systemctl restart "$SERVICE"
sante || fail "Le site ne répond pas sur /sante (journalctl -u $SERVICE)."

trap - ERR EXIT
ok "Ciné tourne maintenant depuis son dépôt git ($APP_HOME, branche $BRANCHE)."
echo
echo "Ce qu'il reste à faire, toi :"
echo "  1. Ouvrir https://cine.super-nono.cc et vérifier que tout est là."
echo "  2. Installer l'agent du panel dans ce conteneur (hub → panel → Ciné)."
echo "  3. Quand tout marche : supprimer $ANCIEN et /opt/cinetheque-src"
echo "     (rm -rf $ANCIEN /opt/cinetheque-src), et garder ou jeter $ARCHIVE."
echo "  /etc/cinetheque (.env, config.json) n'a pas été touché."
