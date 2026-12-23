# MLflow avec les pilotes que l'image officielle n'embarque pas.
#
# Trouve en lancant la composition pour la premiere fois : l'image
# `ghcr.io/mlflow/mlflow:v2.17.2` demarre, puis meurt sur
# `ModuleNotFoundError: No module named 'psycopg2'` des qu'on lui donne un
# `--backend-store-uri postgresql://`. Elle ne contient aucun pilote de base
# de donnees : telle quelle, elle ne sait parler qu'a SQLite.
#
# `boto3` manque pour la meme raison, et aurait casse juste apres sur
# `--default-artifact-root s3://`.
#
# Le §3 demande PostgreSQL et un stockage objet : on ajoute les deux pilotes
# plutot que de replier MLflow sur SQLite, ce qui aurait masque l'ecart.
FROM ghcr.io/mlflow/mlflow:v2.17.2

RUN pip install --no-cache-dir psycopg2-binary==2.9.10 boto3==1.35.76
