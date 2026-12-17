"""Construit les fronts de référence des instances tri-objectif du MO-MKP.

Front de référence = union non dominée des fronts obtenus par 5 algorithmes :
  - NSGA2, NSGA3, MOEA/D et SMS-EMOA (pymoo), avec réparation et initialisation gloutonnes ;
  - l'ACO (WeightACO.c) avec l'heuristique de BASE (prompts/tri_mkp_aco/seed_func.txt).
Chaque algorithme est lancé avec les graines SEEDS (5 graines).

Pour que la référence soit solide :
  - budget élevé (POP_SIZE x N_GEN évaluations par exécution pymoo, ACO_MAXCYCLE cycles pour l'ACO) ;
  - chaque exécution pymoo garde une archive externe de TOUTES les solutions faisables non
    dominées rencontrées, pas seulement la population finale (limitée à POP_SIZE points).

Usage (depuis n'importe quel dossier) :
    python calculate_ref_pareto_set.py train                 # tous les algorithmes
    python calculate_ref_pareto_set.py val
    python calculate_ref_pareto_set.py train smsemoa         # seulement les algorithmes nommés
    python calculate_ref_pareto_set.py val smsemoa
Avec des algorithmes nommés (parmi nsga2, nsga3, moead, smsemoa, aco), seuls ceux-là sont
relancés ; les fronts déjà calculés des autres algorithmes sont réutilisés tels quels, puis
le front de référence (final_pareto_file.txt et _dat) est reconstruit à partir des 5.
"""
import os
import re
import shutil
import subprocess
import sys
import time

import numpy as np

from pymoo.config import Config
Config.warnings['not_compiled'] = False
from pymoo.algorithms.moo.moead import MOEAD
from pymoo.algorithms.moo.nsga2 import NSGA2
from pymoo.algorithms.moo.nsga3 import NSGA3
from pymoo.algorithms.moo.sms import SMSEMOA
from pymoo.core.callback import Callback
from pymoo.core.problem import ElementwiseProblem
from pymoo.core.repair import Repair
from pymoo.core.sampling import Sampling
from pymoo.decomposition.tchebicheff import Tchebicheff
from pymoo.operators.crossover.pntx import TwoPointCrossover
from pymoo.operators.mutation.bitflip import BitflipMutation
from pymoo.optimize import minimize
from pymoo.util.ref_dirs import get_reference_directions

WORK_DIR = os.path.dirname(os.path.abspath(__file__))
N_OBJ = 3

# L'ACO de référence utilise TOUJOURS l'heuristique de base (prompts/<problème>/seed_func.txt),
# jamais le contenu courant de gpt.c (que ReEvo réécrit à chaque évaluation et en fin de run).
SEED_FUNC_FILE = os.path.join(WORK_DIR, "..", "..", "prompts", "tri_mkp_aco", "seed_func.txt")
SEED_HEURISTIC_C = "seed_heuristic_reference.c"
# Copie de WeightACO.c avec le nombre de graines et de cycles de la référence :
# WeightACO.c lui-même (utilisé par eval.py) n'est jamais modifié.
ACO_REFERENCE_C = "reference_WeightACO.c"
# Nom volontairement différent de "WeightACO_*" : main.py/sweep() supprime ces exécutables.
ACO_EXE = "reference_WeightACO"
NONDOMINATED_EXE = os.path.join(WORK_DIR, "nondominated.exe")

SEEDS = [1, 2, 3, 4, 5]

# --- Budget des algorithmes pymoo -------------------------------------------
POP_SIZE = 200
N_GEN = 1000                    # 200 000 évaluations par exécution
MOEAD_N_NEIGHBORS = 20          # T = 20, valeur de l'article original de MOEA/D

# --- Budget de l'ACO --------------------------------------------------------
# WeightACO parcourt les 401 vecteurs de poids en aller-retour : 802 cycles = 1 aller-retour
# (valeur utilisée pendant l'évolution par eval.py). La référence en fait 2.
ACO_MAXCYCLE = 1604


# ---------------------------------------------------------------------------
# ACO avec l'heuristique de base
# ---------------------------------------------------------------------------

def write_seed_heuristic():
    """Écrit l'heuristique de base dans un fichier C dédié et renvoie son nom."""
    with open(SEED_FUNC_FILE, "r", encoding="utf-8") as f:
        seed_code = f.read()
    with open(os.path.join(WORK_DIR, SEED_HEURISTIC_C), "w", encoding="utf-8") as f:
        f.write('#include "HBACO.h"\n#include <math.h>\n' + seed_code + "\n")
    return SEED_HEURISTIC_C


def write_reference_aco_source():
    """Copie WeightACO.c en fixant le nombre de graines (boucle k = 1..n) et de cycles."""
    with open(os.path.join(WORK_DIR, "WeightACO.c"), "r", encoding="utf-8", errors="replace") as f:
        source = f.read()
    substitutions = [
        (r"for\s*\(\s*k\s*=\s*1\s*;\s*k\s*<=\s*\d+\s*;", f"for(k=1;k<={len(SEEDS)};"),
        (r"int\s+maxcycle\s*=\s*\d+\s*;", f"int maxcycle={ACO_MAXCYCLE};"),
    ]
    for pattern, replacement in substitutions:
        source, n = re.subn(pattern, replacement, source)
        if n != 1:
            raise RuntimeError(f"WeightACO.c : motif '{pattern}' trouvé {n} fois (1 attendu)")
    with open(os.path.join(WORK_DIR, ACO_REFERENCE_C), "w", encoding="utf-8") as f:
        f.write(source)
    return ACO_REFERENCE_C


def compile(WORK_DIR, c_file_name, exe_file_name, heuristic_file):
    run_cmd = ["gcc", c_file_name, heuristic_file, "-o", exe_file_name]

    result = subprocess.run(run_cmd, cwd=WORK_DIR, encoding="utf-8", errors="replace")

    if result.returncode != 0:
        raise RuntimeError("Erreur de compilation")


def run_aco(WORK_DIR, executable, args=[]):
    exe_path = os.path.join(WORK_DIR, f"{executable}.exe")
    run_cmd = [exe_path] + args

    try:
        # stdout de l'ACO (un "cycle k" par cycle) ignoré : seul le fichier de résultats compte
        result = subprocess.run(run_cmd, cwd=WORK_DIR, encoding="utf-8", errors="replace",
                                stdout=subprocess.DEVNULL)
    except FileNotFoundError as e:
        print(f"[ERREUR] FileNotFoundError : {e}")
        raise

    if result.returncode != 0:
        print(f"Erreur à l'exécution (code {result.returncode})")
        sys.exit(1)


def extraire_pareto_sets(fichier_entree, dossier_sortie, n_dim):
    """Découpe le fichier de résultats de l'ACO (un bloc par graine, commençant par
    "mcycle") en fichiers pareto_front_aco_seed_<k>.txt, objectifs négés (minimisation)."""
    os.makedirs(dossier_sortie, exist_ok=True)

    fichier_sortie = None
    compteur = 0

    with open(fichier_entree, 'r', encoding="utf-8", errors="replace") as f:
        for ligne in f:
            ligne = ligne.strip()
            if not ligne:
                continue
            if ligne.startswith("mcycle"):
                if fichier_sortie:
                    fichier_sortie.close()
                compteur += 1
                chemin = os.path.join(dossier_sortie, f"pareto_front_aco_seed_{compteur}.txt")
                fichier_sortie = open(chemin, 'w', encoding="utf-8")
                continue

            # Écrire uniquement les lignes de points (n_dim flottants)
            parties = ligne.split()
            if len(parties) == n_dim:
                try:
                    parties_negatives = [-1 * float(x) for x in parties]
                    ligne_negative = "\t".join(str(v) for v in parties_negatives)

                    fichier_sortie.write(ligne_negative + "\n")
                except ValueError:
                    pass

    if fichier_sortie:
        fichier_sortie.close()

    print(f"{compteur} fichiers créés dans '{dossier_sortie}'")
    if compteur != len(SEEDS):
        raise RuntimeError(f"L'ACO a produit {compteur} fronts au lieu de {len(SEEDS)}")


def robust_remove(path, retries=10, delay=0.5):
    for _ in range(retries):
        try:
            if os.path.isdir(path):
                shutil.rmtree(path)
            elif os.path.exists(path):
                os.remove(path)
            return True
        except OSError:
            time.sleep(delay)
    return False


# ---------------------------------------------------------------------------
# Problème pymoo
# ---------------------------------------------------------------------------

def read_instance(filename):

    with open(filename, "r", encoding="utf-8") as f:
        lines = [l.strip() for l in f if l.strip()]

    n_obj, n_items = map(int, lines[0].split())

    capacities = np.zeros(n_obj)
    weights = np.zeros((n_obj, n_items))
    profits = np.zeros((n_obj, n_items))

    idx = 1

    for obj in range(n_obj):

        capacities[obj] = float(lines[idx])
        idx += 1

        for item in range(n_items):

            idx += 1  # item_x

            weights[obj, item] = float(lines[idx])
            idx += 1

            profits[obj, item] = float(lines[idx])
            idx += 1

    return n_items, n_obj, capacities, weights, profits


class MOMDKP(ElementwiseProblem):
    """constrained=False : contraintes de capacité non déclarées à pymoo (MOEA/D de pymoo
    refuse les problèmes contraints). La faisabilité est alors garantie par GreedyRepair,
    appliquée à toute solution avant évaluation, et revérifiée dans l'archive."""

    def __init__(self, filename, constrained=True):

        self.n_items, self.n_obj, self.capacities, \
        self.weights, self.profits = read_instance(filename)
        self.constrained = constrained

        super().__init__(
            n_var=self.n_items,
            n_obj=self.n_obj,
            n_ieq_constr=self.n_obj if constrained else 0,
            xl=0,
            xu=1
        )

    def _evaluate(self, x, out, *args, **kwargs):
        # Même calcul (produit matriciel) que dans greedy_repair_fill, pour que les
        # solutions réparées soient jugées faisables exactement de la même façon.
        out["F"] = -(self.profits @ x)
        if self.constrained:
            out["G"] = self.weights @ x - self.capacities


# ---------------------------------------------------------------------------
# Réparation et initialisation gloutonnes (opérateurs classiques pour le MO-MKP)
# ---------------------------------------------------------------------------

def greedy_repair_fill(problem, x, lam):
    """Rend une solution faisable puis la complète de façon gloutonne.

    Rentabilité d'un objet j pour le vecteur de poids d'objectifs lam :
        ratio(j) = (sum_i lam_i * profit_i[j]) / (sum_k weight_k[j] / capacity_k)
    1) tant qu'une capacité est dépassée, on retire l'objet pris le moins rentable ;
    2) on ajoute ensuite, du plus rentable au moins rentable, chaque objet qui tient encore
       (tous les profits étant positifs, une solution maximale domine faiblement ses sous-ensembles).
    Faire varier lam d'une solution à l'autre préserve la diversité le long du front.
    """
    weights, capacities = problem.weights, problem.capacities
    usage = (weights / capacities[:, None]).sum(axis=0)
    ratio = (lam @ problem.profits) / np.maximum(usage, 1e-12)
    x = np.asarray(x, dtype=bool).copy()

    w_items = weights.T.tolist()          # w_items[j][k] : poids de l'objet j sur la ressource k
    caps = capacities.tolist()
    load = (weights @ x).tolist()

    # 1) réparation
    if any(l > c for l, c in zip(load, caps)):
        for j in np.argsort(ratio):
            if x[j]:
                x[j] = False
                load = [l - w for l, w in zip(load, w_items[j])]
                if all(l <= c for l, c in zip(load, caps)):
                    break
    # 2) complétion gloutonne
    for j in np.argsort(-ratio):
        if not x[j] and all(l + w <= c for l, w, c in zip(load, w_items[j], caps)):
            x[j] = True
            load = [l + w for l, w in zip(load, w_items[j])]
    # 3) sécurité : les sommes incrémentales peuvent différer de l'évaluation par arrondi
    while np.any(weights @ x > capacities):
        taken = np.flatnonzero(x)
        x[taken[np.argmin(ratio[taken])]] = False
    return x


class GreedyRepair(Repair):
    """Réparation + complétion gloutonne de chaque descendant, avec un vecteur de poids
    d'objectifs tiré au hasard (Dirichlet uniforme) pour chaque solution."""

    def _do(self, problem, X, random_state=None, **kwargs):
        rng = random_state if random_state is not None else np.random.default_rng()
        X = np.asarray(X, dtype=bool).copy()
        for i in range(len(X)):
            X[i] = greedy_repair_fill(problem, X[i], rng.dirichlet(np.ones(problem.n_obj)))
        return X


class GreedySampling(Sampling):
    """Population initiale :
    - moitié de solutions gloutonnes construites à partir du sac vide, avec des poids
      d'objectifs variés (les premières sur un seul objectif, pour couvrir les extrémités) ;
    - moitié de solutions aléatoires, réparées puis complétées."""

    def _do(self, problem, n_samples, random_state=None, **kwargs):
        rng = random_state if random_state is not None else np.random.default_rng()
        X = np.zeros((n_samples, problem.n_var), dtype=bool)
        n_greedy = n_samples // 2
        for s in range(n_samples):
            if s < min(problem.n_obj, n_greedy):
                lam = np.eye(problem.n_obj)[s]
            else:
                lam = rng.dirichlet(np.ones(problem.n_obj))
            if s < n_greedy:
                start = np.zeros(problem.n_var, dtype=bool)
            else:
                start = rng.random(problem.n_var) < 0.5
            X[s] = greedy_repair_fill(problem, start, lam)
        return X


# ---------------------------------------------------------------------------
# Archive externe des solutions non dominées
# ---------------------------------------------------------------------------

def update_archive(A, C):
    """Fusionne les points C dans l'archive non dominée A (minimisation, sans doublons)."""
    if len(C) == 0:
        return A
    C = np.unique(C, axis=0)
    # points de C faiblement dominés (ou égaux) par un point de l'archive : rejetés
    if len(A):
        weakly_dominated = np.all(A[None, :, :] <= C[:, None, :], axis=2).any(axis=1)
        C = C[~weakly_dominated]
        if len(C) == 0:
            return A
    # non-dominance à l'intérieur de C (les doublons ont déjà été retirés)
    le = np.all(C[None, :, :] <= C[:, None, :], axis=2)   # le[i, j] : C[j] <= C[i]
    np.fill_diagonal(le, False)
    C = C[~le.any(axis=1)]
    # points de l'archive dominés par un nouveau point : retirés
    if len(A):
        dominated = (np.all(C[None, :, :] <= A[:, None, :], axis=2)
                     & np.any(C[None, :, :] < A[:, None, :], axis=2)).any(axis=1)
        A = A[~dominated]
    return np.vstack([A, C]) if len(A) else C


class ArchiveCallback(Callback):
    """Après chaque génération, ajoute à l'archive les solutions faisables de la population.
    La faisabilité est recalculée à partir de X, quel que soit l'algorithme."""

    def __init__(self):
        super().__init__()
        self.archive = np.empty((0, N_OBJ))

    def notify(self, algorithm):
        problem = algorithm.problem
        X = np.asarray(algorithm.pop.get("X"), dtype=float)
        F = algorithm.pop.get("F")
        feasible = np.all(X @ problem.weights.T <= problem.capacities, axis=1)
        self.archive = update_archive(self.archive, F[feasible])


# ---------------------------------------------------------------------------
# Algorithmes de l'état de l'art
# ---------------------------------------------------------------------------

# 3 objectifs : n_partitions = 18 donne C(20, 2) = 190 directions, juste en dessous de
# POP_SIZE (NSGA3 demande une population >= nombre de directions ; MOEA/D a 190 individus).
ref_dirs = get_reference_directions("das-dennis", N_OBJ, n_partitions=18)


def make_algorithm(algorithm_class, **kwargs):
    return algorithm_class(
        sampling=GreedySampling(),
        repair=GreedyRepair(),
        crossover=TwoPointCrossover(),
        mutation=BitflipMutation(),
        **kwargs,
    )


# nom -> (fabrique de l'algorithme, problème déclaré avec contraintes ?)
algorithms = {
    "NSGA2": (lambda: make_algorithm(NSGA2, pop_size=POP_SIZE), True),
    "NSGA3": (lambda: make_algorithm(NSGA3, ref_dirs=ref_dirs, pop_size=POP_SIZE), True),
    # MOEA/D : population = nombre de directions ; Tchebycheff, comme dans l'article
    # original pour le MOKP (Zhang & Li, IEEE TEVC 2007)
    "MOEAD": (lambda: make_algorithm(MOEAD, ref_dirs=ref_dirs, n_neighbors=MOEAD_N_NEIGHBORS,
                                     decomposition=Tchebicheff()), False),
    # SMS-EMOA : sélection par contribution à l'hypervolume (Beume et al., EJOR 2007).
    # Version générationnelle de pymoo (POP_SIZE descendants par génération) plutôt que
    # stationnaire (1 descendant) : même budget d'évaluations que NSGA2/NSGA3, coût raisonnable.
    # Avec 3 objectifs, les contributions à l'hypervolume restent exactes (moocore).
    # Contraintes déclarées : la survie de pymoo écarte les infaisables (de toute façon réparés).
    "SMSEMOA": (lambda: make_algorithm(SMSEMOA, pop_size=POP_SIZE), True),
}

algo_names = [a.lower() for a in algorithms.keys()] + ["aco"]


# ---------------------------------------------------------------------------
# Écriture des fronts
# ---------------------------------------------------------------------------

def save_front(path, F):
    """Écrit un front (déjà en minimisation : profits négés)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if F is None or len(F) == 0:
        print(f"ATTENTION : aucune solution faisable trouvée, front vide écrit dans {path}")
        open(path, "w").close()
        return
    np.savetxt(path, np.atleast_2d(F), fmt="%.6f")


def write_reference_union(pareto_files, res_file):
    """(Re)crée res_file avec la concaténation des fronts listés.
    L'ancien fichier et son résultat filtré (_dat) sont supprimés d'abord : relancer le
    script ne mélange donc jamais d'anciens points aux nouveaux."""
    for stale in (res_file, res_file + "_dat"):
        if os.path.exists(stale):
            os.remove(stale)
    n_points = 0
    with open(res_file, "w", encoding="utf-8") as out:
        for pareto_file in pareto_files:
            if not os.path.exists(pareto_file):
                raise FileNotFoundError(f"Front manquant : {pareto_file}")
            with open(pareto_file, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        out.write(line.rstrip("\n") + "\n")
                        n_points += 1
    if n_points == 0:
        raise ValueError(f"Aucun point à concaténer pour {res_file}")
    print(f"{n_points} points concaténés dans {res_file}")


def run_nondominated(args):
    run_cmd = [NONDOMINATED_EXE] + args
    print(f"Exécution : {' '.join(run_cmd)}")
    result = subprocess.run(run_cmd, cwd=WORK_DIR)
    if result.returncode != 0:
        print(f"Erreur à l'exécution (code {result.returncode})")
        sys.exit(1)


# ---------------------------------------------------------------------------
# Programme principal
# ---------------------------------------------------------------------------

def list_instances(mood):
    """Chaque instance : fichier de données, dossier du front de référence, fichier de résultats ACO."""
    if mood == "train":
        return [{"dataset": f"dataset\\mood_train_dataset\\dataset_{i}_instance_100_items_{N_OBJ}_objectifs.txt",
                 "ref_dir": f"dataset\\mood_train_dataset\\ref_dataset_{i}",
                 "aco_result": f"results_train_dataset_{i}.txt"}
                for i in range(5)]
    return [{"dataset": f"dataset\\mood_val_dataset\\dataset_{i}_instance_{nb_items}_items_{N_OBJ}_objectifs.txt",
             "ref_dir": f"dataset\\mood_val_dataset\\ref_dataset_{i}_{nb_items}_items",
             "aco_result": f"results_val_dataset_{i}_{nb_items}_items.txt"}
            for i in range(5) for nb_items in [100, 300]]
            # for i in range(5) for nb_items in [100, 300, 500]]  # 500 items désactivé


if __name__ == "__main__":
    usage = "usage : python calculate_ref_pareto_set.py train|val [" + "|".join(algo_names) + " ...]"
    assert len(sys.argv) >= 2 and sys.argv[1] in ["train", "val"], usage
    mood = sys.argv[1]
    # Algorithmes à (re)lancer : tous par défaut, sinon ceux nommés après train|val
    to_run = [a.lower() for a in sys.argv[2:]] or algo_names
    unknown = [a for a in to_run if a not in algo_names]
    assert not unknown, f"algorithme(s) inconnu(s) : {unknown}\n{usage}"
    # Tous les chemins relatifs (datasets, résultats) sont relatifs au dossier du problème
    os.chdir(WORK_DIR)
    instances = list_instances(mood)

    try:
        pymoo_to_run = {name: algo for name, algo in algorithms.items() if name.lower() in to_run}
        print(f"Exécution de {', '.join(pymoo_to_run) or 'aucun algorithme pymoo'} (pop {POP_SIZE}, "
              f"{N_GEN} générations, graines {SEEDS}) sur les instances du dataset...")
        for algo_name, (algo_factory, constrained) in pymoo_to_run.items():
            for inst in instances:
                problem = MOMDKP(inst["dataset"], constrained=constrained)
                for seed in SEEDS:
                    start = time.time()
                    callback = ArchiveCallback()
                    minimize(problem, algo_factory(), ('n_gen', N_GEN), seed=seed,
                             callback=callback, verbose=False)
                    save_front(os.path.join(inst["ref_dir"], f"pareto_front_{algo_name.lower()}_seed_{seed}.txt"),
                               callback.archive)
                    print(f"{algo_name} | {inst['dataset']} | seed {seed} : "
                          f"{len(callback.archive)} points non dominés ({time.time() - start:.0f} s)")

        if "aco" in to_run:
            print(f"\nLancement de l'ACO avec l'heuristique de base ({ACO_MAXCYCLE} cycles, {len(SEEDS)} graines)...")
            compile(WORK_DIR, write_reference_aco_source(), ACO_EXE, write_seed_heuristic())
            for inst in instances:
                # WeightACO ouvre son fichier de résultats en mode ajout : on repart d'un fichier vide
                robust_remove(inst["aco_result"])
                run_aco(WORK_DIR, ACO_EXE, args=[inst["dataset"], inst["aco_result"]])
                extraire_pareto_sets(inst["aco_result"], inst["ref_dir"], N_OBJ)
        else:
            print("\nACO non relancé : réutilisation des fronts pareto_front_aco_seed_*.txt existants.")

        print(f"\nAlgorithmes exécutés : {', '.join(to_run)}. "
              f"Concaténation des fronts de Pareto des {len(algo_names)} algorithmes...")
        for inst in instances:
            pareto_files = [os.path.join(inst["ref_dir"], f"pareto_front_{algo}_seed_{seed}.txt")
                            for algo in algo_names for seed in SEEDS]
            write_reference_union(pareto_files, os.path.join(inst["ref_dir"], "final_pareto_file.txt"))

        print("\nFiltrage des solutions dominées avec nondominated.exe...")
        for inst in instances:
            run_nondominated(["--union", "--filter", os.path.join(inst["ref_dir"], "final_pareto_file.txt")])

        print("\nVérification de la non-dominance des fronts filtrés...")
        for inst in instances:
            run_nondominated(["--verbose", os.path.join(inst["ref_dir"], "final_pareto_file.txt_dat")])

    finally:
        robust_remove(os.path.join(WORK_DIR, f"{ACO_EXE}.exe"))
        robust_remove(os.path.join(WORK_DIR, SEED_HEURISTIC_C))
        robust_remove(os.path.join(WORK_DIR, ACO_REFERENCE_C))
        for inst in instances:
            robust_remove(inst["aco_result"])
