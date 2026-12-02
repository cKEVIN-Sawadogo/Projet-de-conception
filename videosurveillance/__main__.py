"""Point d'entrée : ``python -m videosurveillance``.

Sous Windows, multiprocessing démarre le processus CALCUL en mode spawn : le
module principal est réimporté dans l'enfant. Tout le démarrage doit donc rester
sous la garde ``if __name__ == "__main__"`` (document des composantes, 2.4).
"""

from multiprocessing import freeze_support


def main() -> int:
    """Lance l'application. À réaliser avec l'Orchestrateur et l'Interface graphique."""
    raise NotImplementedError("Démarrage de l'application : voir les issues v0.1.0 et v0.2.0")


if __name__ == "__main__":
    freeze_support()
    raise SystemExit(main())
