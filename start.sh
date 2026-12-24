#!/bin/sh
# Aggiorna lo schema prima di avviare l'app. Se l'aggiornamento non riesce,
# l'avvio si interrompe: è più sicuro che lavorare con uno schema incompleto.
set -e
flask --app app db upgrade
# Utenti, aziende e termini di pagamento di partenza: si può ripetere.
flask --app app seed
# Più worker e thread: una chiamata lenta a un altro programma non ferma tutti.
exec gunicorn --bind "0.0.0.0:${PORT:-8080}" --workers 3 --worker-class gthread --threads 4 --timeout 60 app:app
