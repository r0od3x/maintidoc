#!/usr/bin/env bash
# L'image du conteneur correspond-elle au code de l'arbre de travail ?
#
# `docker compose up -d` **redemarre** un conteneur ; il ne le reconstruit pas.
# Le piege s'est referme deux fois en une journee : une interface servie par
# une image vieille de huit heures, puis une image construite quatre minutes
# avant un correctif. Dans les deux cas tout repondait HTTP 200.
#
# Ce script compare l'empreinte de `src/maintidoc` dans l'image a celle de
# l'arbre de travail. Il ne corrige rien : il dit s'il faut reconstruire.
set -o pipefail

empreinte_hote() {
  find src/maintidoc -name '*.py' -type f | LC_ALL=C sort |
    xargs sha256sum | sha256sum | cut -d' ' -f1
}

empreinte_image() {
  docker compose exec -T app sh -c "
    find /app/src/maintidoc -name '*.py' -type f | LC_ALL=C sort |
      xargs sha256sum | sed 's#/app/##' | sha256sum | cut -d' ' -f1
  " 2>/dev/null | tr -d '\r'
}

hote=$(empreinte_hote)
image=$(empreinte_image)

if [ -z "$image" ]; then
  echo "conteneur 'app' injoignable — lancer : docker compose up -d app"
  exit 2
fi

printf "  arbre de travail : %s\n  image            : %s\n" "$hote" "$image"
if [ "$hote" = "$image" ]; then
  echo "  => l'image est a jour"
  exit 0
fi
echo "  => IMAGE PERIMEE : lancer 'docker compose build app' puis 'docker compose up -d app'"
exit 1
