"""Point d'entrée : ``python -m videosurveillance``.

Sous Windows, multiprocessing démarre le processus CALCUL en mode spawn : le
module principal est réimporté dans l'enfant. Tout le démarrage doit donc rester
sous la garde ``if __name__ == "__main__"`` (document des composantes, 2.4).
"""

from __future__ import annotations

import sys
import tkinter as tk
from collections.abc import Callable
from multiprocessing import freeze_support
from pathlib import Path
from typing import Any

from videosurveillance.configuration import charger_configuration, charger_secrets
from videosurveillance.interface.ecran_controle import EcranControle
from videosurveillance.orchestrateur import Orchestrateur

CHEMIN_CONFIGURATION = Path("config.toml")
CHEMIN_ENV = Path(".env")


def main(
    chemin_configuration: Path = CHEMIN_CONFIGURATION,
    chemin_env: Path = CHEMIN_ENV,
    *,
    creer_fenetre: Callable[[], Any] = tk.Tk,
) -> int:
    """Lit la configuration et les secrets, crée l'Orchestrateur et ouvre l'écran de contrôle."""
    configuration = charger_configuration(chemin_configuration)
    secrets = charger_secrets(chemin_env)
    orchestrateur = Orchestrateur(configuration, secrets, chemin_configuration)
    try:
        fenetre = creer_fenetre()
        try:
            EcranControle(fenetre, orchestrateur).rafraichir()
            fenetre.mainloop()
        except NotImplementedError:
            print("L'écran de contrôle n'est pas encore réalisé (issue #11).", file=sys.stderr)
            return 1
        finally:
            try:
                fenetre.destroy()
            except tk.TclError:
                pass  # déjà détruite par le bouton de fermeture de la fenêtre
    finally:
        orchestrateur.fermer()
    return 0


if __name__ == "__main__":
    freeze_support()
    raise SystemExit(main())
