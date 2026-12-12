"""MoteurCalculGPU : noyaux OpenCL (PyOpenCL), calcul en entiers ou en virgule fixe.

Chaque noyau reproduit exactement une fonction de moteur_cpu (l'oracle), pour des masques identiques
(EF-19). Les tampons, dont le modèle d'arrière-plan, restent sur le GPU ; seuls le masque binaire et le
décompte des pixels changés reviennent (2.6).

pyopencl est importé dans les méthodes seulement, jamais au niveau du module : le processus principal,
qui importe ce module pour lancer le processus CALCUL, ne le charge jamais.
"""

from __future__ import annotations

import logging

import numpy as np

from videosurveillance.calcul import moteur_cpu as mc
from videosurveillance.configuration import ParametresDetection

journal = logging.getLogger(__name__)

SOURCE_NOYAUX = """
#define RAYON {rayon}
#define DECALAGE {decalage}
__constant int NOYAU[2 * RAYON + 1] = {{{noyau}}};

/* plancher(x / 2^n) : le décalage d'un entier négatif dépend du compilateur en C, pas ici */
inline long shr_plancher(long x, int n) {{
    return x >= 0 ? (x >> n) : -((-x + ((1L << n) - 1)) >> n);
}}

inline int gris_px(__global const uchar *rgb, int i) {{
    return (77 * rgb[3 * i] + 150 * rgb[3 * i + 1] + 29 * rgb[3 * i + 2] + 128) >> 8;
}}

__kernel void reduire_blocs(__global const uchar *rgb, int largeur_src, int ky, int kx,
                            __global uchar *sortie, int largeur) {{
    int x = get_global_id(0), y = get_global_id(1);
    int somme = 0;
    for (int j = 0; j < ky; j++)
        for (int i = 0; i < kx; i++)
            somme += gris_px(rgb, (y * ky + j) * largeur_src + x * kx + i);
    int n = ky * kx;
    sortie[y * largeur + x] = (uchar)((somme + n / 2) / n);
}}

__kernel void reduire_proche(__global const uchar *rgb, int largeur_src, int hauteur_src,
                             __global uchar *sortie, int largeur, int hauteur) {{
    int x = get_global_id(0), y = get_global_id(1);
    int ys = (y * hauteur_src) / hauteur, xs = (x * largeur_src) / largeur;
    sortie[y * largeur + x] = (uchar)gris_px(rgb, ys * largeur_src + xs);
}}

__kernel void flouter(__global const uchar *entree, __global uchar *sortie, int largeur, int hauteur, int axe) {{
    int x = get_global_id(0), y = get_global_id(1);
    int somme = 0;
    for (int k = -RAYON; k <= RAYON; k++) {{
        int xx = axe == 1 ? clamp(x + k, 0, largeur - 1) : x;
        int yy = axe == 0 ? clamp(y + k, 0, hauteur - 1) : y;
        somme += NOYAU[k + RAYON] * entree[yy * largeur + xx];
    }}
    sortie[y * largeur + x] = (uchar)((somme + (1 << (DECALAGE - 1))) >> DECALAGE);
}}

__kernel void filtrer(__global const uchar *entree, __global uchar *sortie, int largeur, int hauteur,
                      int rayon, int axe, int minimum) {{
    int x = get_global_id(0), y = get_global_id(1);
    uchar r = minimum ? 1 : 0;
    for (int k = -rayon; k <= rayon; k++) {{
        int xx = axe == 1 ? x + k : x, yy = axe == 0 ? y + k : y;
        uchar v = (xx >= 0 && xx < largeur && yy >= 0 && yy < hauteur) ? entree[yy * largeur + xx] : 0;
        r = minimum ? min(r, v) : max(r, v);
    }}
    sortie[y * largeur + x] = r;
}}

__kernel void initialiser(__global const uchar *image, __global long *mu, __global long *var, long var_initiale) {{
    int i = get_global_id(0);
    mu[i] = (long)image[i] << 8;
    var[i] = var_initiale;
}}

__kernel void comparer(__global const uchar *image, __global const long *mu, __global const long *var,
                       __global const uchar *exclusion, __global uchar *brut, __global int *compte,
                       int simple, long seuil_simple, long seuil_min, long seuil_max, long coef) {{
    int i = get_global_id(0);
    long d = ((long)image[i] << 8) - mu[i];
    long seuil = simple ? seuil_simple : clamp(var[i] * coef, seuil_min, seuil_max);
    uchar m = (d * d > seuil) && exclusion[i] == 0;
    brut[i] = m;
    if (m) atomic_inc(compte);
}}

__kernel void mettre_a_jour(__global const uchar *image, __global long *mu, __global long *var,
                            __global const uchar *masque, int tout_calme, long alpha, long alpha_mvt) {{
    int i = get_global_id(0);
    long d = ((long)image[i] << 8) - mu[i];
    int calme = tout_calme || masque[i] == 0;
    long taux = calme ? alpha : alpha_mvt;
    mu[i] = mu[i] + shr_plancher(taux * d + 32768, 16);
    if (calme) {{
        long d2 = shr_plancher(d * d, 8);
        var[i] = var[i] + shr_plancher(alpha * (d2 - var[i]) + 32768, 16);
    }}
}}
"""


NOYAUX = ("reduire_blocs", "reduire_proche", "flouter", "filtrer", "initialiser", "comparer", "mettre_a_jour")


def _source() -> str:
    return SOURCE_NOYAUX.format(
        rayon=mc.RAYON_FLOU, decalage=mc.DECALAGE_FLOU, noyau=", ".join(str(c) for c in mc.NOYAU_FLOU)
    )


def _choisir_appareil(cl, appareils: str):
    """Premier GPU OpenCL ; avec appareils="tout", n'importe quel périphérique (pocl pour les tests)."""
    for plateforme in cl.get_platforms():
        for appareil in plateforme.get_devices():
            if appareils == "tout" or appareil.type & cl.device_type.GPU:
                return plateforme, appareil
    raise RuntimeError("aucun GPU OpenCL trouvé")


class MoteurCalculGPU:
    """Gaussienne mobile sur le GPU ; mêmes règles et mêmes entiers que MoteurCalculCPU."""

    nom = "GPU"

    def __init__(self, parametres: ParametresDetection | None = None, *, appareils: str = "gpu") -> None:
        import pyopencl as cl  # import différé : processus CALCUL seulement

        self._cl = cl
        plateforme, appareil = _choisir_appareil(cl, appareils)
        self.description = f"{appareil.name.strip()} ({plateforme.name.strip()})"
        self._ctx = cl.Context([appareil])
        self._file = cl.CommandQueue(self._ctx)
        programme = cl.Program(self._ctx, _source()).build()  # échec de compilation : repli sur le CPU
        self._k = {nom: cl.Kernel(programme, nom) for nom in NOYAUX}  # créés une seule fois
        self._p = parametres or ParametresDetection()
        self._forme: tuple[int, int] | None = None  # forme de traitement des tampons
        self._forme_image: tuple[int, int] | None = None
        self._modele_pret = False
        self._vues = 0
        self._exclusion_a_jour = False
        self._surveilles = 0
        self._tampons: dict[str, object] = {}

    # Interface MoteurCalcul

    def appliquer_parametres(self, p: ParametresDetection) -> None:
        ancien = self._p
        self._p = p
        if tuple(p.resolution_traitement) != tuple(ancien.resolution_traitement):
            self.reinitialiser()
        elif tuple(p.zones_exclues) != tuple(ancien.zones_exclues):
            self._exclusion_a_jour = False

    def reinitialiser(self) -> None:
        self._modele_pret = False
        self._vues = 0
        self._exclusion_a_jour = False

    def calculer_masque(self, image: np.ndarray) -> tuple[np.ndarray, float, bool]:
        forme_image = image.shape[:2]
        forme = self._pretraiter(image)
        vide = np.zeros(forme, np.uint8)
        if not self._modele_pret or self._forme_image != forme_image:
            self._initialiser(forme_image)
            return vide, 0.0, False

        self._preparer_exclusion(forme_image, forme)
        fraction = self._comparer()
        if self._vues < mc.images_apprentissage(self._p):
            self._mettre_a_jour(tout_calme=True)
            return vide, fraction, False
        if fraction > mc.FRACTION_MAX:
            journal.warning(
                "plus de %.0f %% de l'image a changé (%.1f %%) : modèle réinitialisé (EF-08)",
                mc.FRACTION_MAX * 100,
                fraction * 100,
            )
            self._initialiser(forme_image)
            return vide, fraction, True
        self._nettoyer_tampon("brut", "masque")
        self._mettre_a_jour(tout_calme=False)
        masque = np.empty(forme, np.uint8)
        self._cl.enqueue_copy(self._file, masque, self._tampons["masque"])
        return masque, fraction, False

    def fermer(self) -> None:
        """Libère les tampons du GPU (CommandeArret)."""
        self._file.finish()
        for tampon in self._tampons.values():
            tampon.release()
        self._tampons.clear()

    # Méthodes de vérification (comparées au moteur CPU par les tests)

    def pretraiter(self, image: np.ndarray) -> np.ndarray:
        forme = self._pretraiter(image)
        sortie = np.empty(forme, np.uint8)
        self._cl.enqueue_copy(self._file, sortie, self._tampons["reduite"])
        return sortie

    def nettoyer(self, masque: np.ndarray) -> np.ndarray:
        self._allouer(masque.shape)
        self._cl.enqueue_copy(self._file, self._tampons["brut"], np.ascontiguousarray(masque, np.uint8))
        self._nettoyer_tampon("brut", "masque")
        sortie = np.empty(masque.shape, np.uint8)
        self._cl.enqueue_copy(self._file, sortie, self._tampons["masque"])
        return sortie

    # Étapes sur le GPU

    def _allouer(self, forme: tuple[int, int]) -> None:
        if self._forme == forme:
            return
        cl, n = self._cl, forme[0] * forme[1]
        for tampon in self._tampons.values():
            tampon.release()
        lw = cl.mem_flags.READ_WRITE
        self._tampons = {nom: cl.Buffer(self._ctx, lw, n) for nom in ("reduite", "temp", "brut", "masque", "exclusion")}
        self._tampons |= {nom: cl.Buffer(self._ctx, lw, 8 * n) for nom in ("mu", "var")}
        self._tampons["compte"] = cl.Buffer(self._ctx, lw, 4)
        self._forme = forme
        self._modele_pret = False
        self._exclusion_a_jour = False

    def _pretraiter(self, image: np.ndarray) -> tuple[int, int]:
        """Gris et réduction, puis flou horizontal et vertical ; résultat dans le tampon « reduite »."""
        cl = self._cl
        h_src, l_src = image.shape[:2]
        hauteur, largeur = mc.taille_traitement((h_src, l_src), self._p.resolution_traitement)
        self._allouer((hauteur, largeur))
        rgb = cl.Buffer(
            self._ctx, cl.mem_flags.READ_ONLY | cl.mem_flags.COPY_HOST_PTR, hostbuf=np.ascontiguousarray(image)
        )
        t = self._tampons
        if h_src % hauteur == 0 and l_src % largeur == 0:
            self._k["reduire_blocs"](
                self._file, (largeur, hauteur), None, rgb, np.int32(l_src),
                np.int32(h_src // hauteur), np.int32(l_src // largeur), t["temp"], np.int32(largeur),
            )  # fmt: skip
        else:
            self._k["reduire_proche"](
                self._file, (largeur, hauteur), None, rgb, np.int32(l_src), np.int32(h_src),
                t["temp"], np.int32(largeur), np.int32(hauteur),
            )  # fmt: skip
        dims = (np.int32(largeur), np.int32(hauteur))
        self._k["flouter"](self._file, (largeur, hauteur), None, t["temp"], t["masque"], *dims, np.int32(1))
        self._k["flouter"](self._file, (largeur, hauteur), None, t["masque"], t["reduite"], *dims, np.int32(0))
        rgb.release()
        return hauteur, largeur

    def _filtrer(self, entree: str, sortie: str, cote: int, minimum: bool) -> None:
        hauteur, largeur = self._forme
        t, rayon = self._tampons, np.int32(cote // 2)
        dims = (np.int32(largeur), np.int32(hauteur))
        mini = np.int32(1 if minimum else 0)
        self._k["filtrer"](self._file, (largeur, hauteur), None, t[entree], t["temp"], *dims, rayon, np.int32(1), mini)
        self._k["filtrer"](self._file, (largeur, hauteur), None, t["temp"], t[sortie], *dims, rayon, np.int32(0), mini)

    def _nettoyer_tampon(self, entree: str, sortie: str) -> None:
        """Ouverture 3 x 3 puis fermeture 5 x 5, comme moteur_cpu.nettoyer."""
        self._filtrer(entree, sortie, 3, minimum=True)
        self._filtrer(sortie, sortie, 3, minimum=False)
        self._filtrer(sortie, sortie, 5, minimum=False)
        self._filtrer(sortie, sortie, 5, minimum=True)

    def _initialiser(self, forme_image: tuple[int, int]) -> None:
        n = self._forme[0] * self._forme[1]
        t = self._tampons
        self._k["initialiser"](self._file, (n,), None, t["reduite"], t["mu"], t["var"], np.int64(mc.VAR_INITIALE))
        self._modele_pret = True
        self._vues = 1
        self._forme_image = forme_image
        self._exclusion_a_jour = False

    def _preparer_exclusion(self, forme_image: tuple[int, int], forme: tuple[int, int]) -> None:
        if self._exclusion_a_jour:
            return
        exclusion = mc.masque_exclusion(self._p.zones_exclues, forme_image, forme)
        self._cl.enqueue_copy(self._file, self._tampons["exclusion"], exclusion)
        self._surveilles = int(exclusion.size - np.count_nonzero(exclusion))
        self._exclusion_a_jour = True

    def _comparer(self) -> float:
        cl, t = self._cl, self._tampons
        n = self._forme[0] * self._forme[1]
        compte = np.zeros(1, np.int32)
        cl.enqueue_copy(self._file, t["compte"], compte)
        q2 = 2 * mc.Q
        self._k["comparer"](
            self._file, (n,), None, t["reduite"], t["mu"], t["var"], t["exclusion"], t["brut"], t["compte"],
            np.int32(1 if self._p.mode == "simple" else 0), np.int64(int(self._p.seuil_fixe) ** 2 << q2),
            np.int64(mc.SEUIL_MIN**2 << q2), np.int64(mc.SEUIL_MAX**2 << q2), np.int64(mc.COEF_SEUIL),
        )  # fmt: skip
        cl.enqueue_copy(self._file, compte, t["compte"])
        return float(compte[0]) / self._surveilles if self._surveilles else 0.0

    def _mettre_a_jour(self, tout_calme: bool) -> None:
        a = mc.alpha(self._p)
        alpha = mc.taux_q16(a)
        if tout_calme:
            alpha = max(alpha, mc.taux_q16(1.0 / (self._vues + 1)))
        alpha_mvt = mc.taux_q16(a / mc.DIVISEUR_MOUVEMENT)
        n = self._forme[0] * self._forme[1]
        t = self._tampons
        self._k["mettre_a_jour"](
            self._file, (n,), None, t["reduite"], t["mu"], t["var"], t["masque"],
            np.int32(1 if tout_calme else 0), np.int64(alpha), np.int64(alpha_mvt),
        )  # fmt: skip
        self._vues += 1
