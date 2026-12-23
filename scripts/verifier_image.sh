#!/usr/bin/env bash
# L'image du conteneur correspond-elle au code de l'arbre de travail ?
#
# `docker compose up -d` **redemarre** un conteneur ; il ne le reconstruit pas,
# et `docker compose build` ne recree pas le conteneur. Le piege s'est referme
# trois fois en une journee, chaque fois avec tous les services en HTTP 200.
#
# Les fins de ligne sont normalisees avant l'empreinte. Sans cela, le depot
# etant en CRLF sous Windows et l'image en LF, **les 87 fichiers** different et
# le script annonce « perimee » quelle que soit l'image — un faux positif qui
# ressemble exactement a une vraie detection. La premiere version de ce script
# a ainsi signale une image effectivement perimee, par chance et non par
# mesure.
set -o pipefail

# Empreinte : pour chaque fichier, son chemin relatif puis l'empreinte de son
# contenu prive des retours chariot. Le chemin est inclus pour qu'un simple
# renommage soit detecte.
empreintes() {
  local racine="$1" prefixe="$2"
  find "$racine" -name '*.py' -type f | LC_ALL=C sort | while read -r f; do
    printf '%s %s\n' "${f#"$prefixe"}" "$(tr -d '\r' < "$f" | sha256sum | cut -d' ' -f1)"
  done
}

hote=$(empreintes "src/maintidoc" "src/" | sha256sum | cut -d' ' -f1)
image=$(docker compose exec -T app sh -c '
  find /app/src/maintidoc -name "*.py" -type f | LC_ALL=C sort | while read -r f; do
    printf "%s %s\n" "${f#/app/src/}" "$(tr -d "\r" < "$f" | sha256sum | cut -d" " -f1)"
  done | sha256sum | cut -d" " -f1
' 2>/dev/null | tr -d '\r')

if [ -z "$image" ]; then
  echo "  conteneur 'app' injoignable — lancer : docker compose up -d app"
  exit 2
fi

printf "  arbre de travail : %s\n  image            : %s\n" "$hote" "$image"
if [ "$hote" = "$image" ]; then
  echo "  => l'image est a jour"
  exit 0
fi
echo "  => IMAGE PERIMEE : 'docker compose build app' PUIS 'docker compose up -d app'"
exit 1
