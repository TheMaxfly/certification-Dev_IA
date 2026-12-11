"""API du modèle : une question entre, les séries classées par le modèle d'embedding
en service sortent, avec leurs passages (E3, étape 2)."""

from importlib.metadata import version

#: La version du paquet : celle des réponses (`version_api`), de `/v1/info` et de
#: l'image ; elle monte à chaque changement des sources servies.
__version__ = version("api-modele")
#: La version du contrat : `info.version` du document OpenAPI (`contrat/`), que lisent
#: les clients. Elle ne monte que lorsque le document change (une route, un champ, une
#: valeur, un en-tête documenté) ; un changement de comportement sans changement du
#: document monte la version du paquet seule.
VERSION_CONTRAT = "1.5.1"
