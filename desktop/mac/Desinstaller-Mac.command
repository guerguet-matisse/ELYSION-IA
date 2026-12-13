#!/bin/bash
# Retire ELYSION et son agent de ce Mac (l'index local est supprimé ; vos fichiers ne sont jamais touchés).
AGENT="$HOME/Library/LaunchAgents/fr.elysion.agent.plist"
launchctl bootout "gui/$(id -u)" "$AGENT" 2>/dev/null || true
rm -f "$AGENT"
rm -rf "$HOME/Applications/ELYSION.app" "$HOME/Library/Application Support/ELYSION"
echo "ELYSION a été retiré. Pensez à retirer aussi ce Mac dans ELYSION (Paramètres > Mes PC)."
