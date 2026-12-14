#!/bin/bash
# Installe ELYSION sur un Mac : application dans ~/Applications, agent lancé à chaque ouverture de session.
# Double-cliquez sur ce fichier (si macOS le bloque : clic droit > Ouvrir).
set -euo pipefail
cd "$(dirname "$0")"
case "$(uname -m)" in arm64) BIN="ELYSION-arm64" ;; *) BIN="ELYSION-intel" ;; esac
[ -f "$BIN" ] || { echo "Fichier $BIN introuvable à côté de ce script."; exit 1; }
CONF="$HOME/Library/Application Support/ELYSION"
mkdir -p "$CONF" && chmod 700 "$CONF"
if [ ! -f "$CONF/ELYSION.ini" ]; then
  read -r -p "Adresse du serveur ELYSION (ex. https://elysion.monentreprise.local) : " URL
  [[ "$URL" =~ ^https?://[^[:space:]/]+ ]] || { echo "Adresse invalide."; exit 1; }
  printf '; Adresse du serveur ELYSION\nurl=%s\nautostart=false\n' "${URL%/}" > "$CONF/ELYSION.ini"
fi
APP="$HOME/Applications/ELYSION.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/ELYSION" && chmod 755 "$APP/Contents/MacOS/ELYSION"
[ -f elysion.png ] && cp elysion.png "$APP/Contents/Resources/"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>ELYSION</string><key>CFBundleIdentifier</key><string>fr.elysion.app</string>
<key>CFBundleExecutable</key><string>ELYSION</string><key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.6.1</string><key>LSMinimumSystemVersion</key><string>11.0</string>
</dict></plist>
PLIST
# binaire non signé distribué en interne : retire la mise en quarantaine de CETTE application uniquement
xattr -dr com.apple.quarantine "$APP" 2>/dev/null || true
AGENT="$HOME/Library/LaunchAgents/fr.elysion.agent.plist"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$AGENT" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>fr.elysion.agent</string>
<key>ProgramArguments</key><array><string>$APP/Contents/MacOS/ELYSION</string><string>--agent</string></array>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>ProcessType</key><string>Background</string>
</dict></plist>
PLIST
launchctl bootout "gui/$(id -u)" "$AGENT" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$AGENT"
echo "ELYSION est installé dans ~/Applications, et l'agent démarre à chaque ouverture de session."
echo "macOS va demander l'accès aux dossiers Documents, Bureau et Téléchargements : acceptez pour qu'ELYSION y cherche."
sleep 1
"$APP/Contents/MacOS/ELYSION" --agent-settings
