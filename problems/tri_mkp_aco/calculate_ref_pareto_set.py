"""Construit les fronts de référence des instances tri-objectif du MO-MKP.

Front de référence = union non dominée des fronts obtenus par :
  - NSGA2, NSGA3 et SMS-EMOA (pymoo), avec réparation et initialisation gloutonnes ;
  - l'ACO (WeightACO.c) avec l'heuristique de BASE (prompts/tri_mkp_aco/seed_func.txt).
Chaque méthode est lancée avec les graines SEEDS.

Usage (depuis n'importe quel dossier) :
    python calculate_ref_pareto_set.py train
    python calculate_ref_pareto_set.py val
"""
import os
import shutil
import subprocess
import sys
import time

import numpy as np

from pymoo.config import Config
Config.warnings['not_compiled'] = False
from pymoo.algorithms.moo.nsga2 import NSGA2
from pymoo.algorithms.moo.nsga3 import NSGA3
from pymoo.algorithms.moo.sms import SMSEMOA
from pymoo.core.problem import ElementwiseProblem
from pymoo.core.repair import Repair
from pymoo.core.sampling import Sampling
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
# Nom volontairement différent de "WeightACO_*" : main.py/sweep() supprime ces exécutables.
ACO_EXE = "reference_WeightACO"
NONDOMINATED_EXE = os.path.join(WORK_DIR, "nondominated.exe")

POP_SIZE = 100
N_GEN = 300
SEEDS = [1, 2, 3]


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


def compile(WORK_DIR, c_file_name, exe_file_name, heuristic_file):
    run_cmd = ["gcc", c_file_name, heuristic_file, "-o", exe_file_name]

    result = subprocess.run(run_cmd, cwd=WORK_DIR, encoding="utf-8", errors="replace")

    if result.returncode != 0:
        raise RuntimeError("Erreur de compilation")


def run_aco(WORK_DIR, executable, args=[]):
    exe_path = os.path.join(WORK_DIR, f"{executable}.exe")
    run_cmd = [exe_path] + args

    try:
        result = subprocess.run(run_cmd, cwd=WORK_DIR, encoding="utf-8", errors="replace")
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

    def __init__(self, filename):

        self.n_items, self.n_obj, self.capacities, \
        self.weights, self.profits = read_instance(filename)

        super().__init__(
            n_var=self.n_items,
            n_obj=self.n_obj,
            n_ieq_constr=self.n_obj,
            xl=0,
            xu=1
        )

    def _evaluate(self, x, out, *args, **kwargs):
        # Même calcul (produit matriciel) que dans greedy_repair_fill, pour que les
        # solutions réparées soient jugées faisables exactement de la même façon.
        out["F"] = -(self.profits @ x)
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
# Algorithmes de l'état de l'art
# ---------------------------------------------------------------------------

# 3 objectifs : n_partitions = 12 donne C(14, 2) = 91 directions, compatible avec une
# population de 100 (l'ancien réglage, 49, en donnait 1275 : population 13 fois plus grande).
ref_dirs = get_reference_directions("das-dennis", N_OBJ, n_partitions=12)


def make_algorithm(algorithm_class, **kwargs):
    return algorithm_class(
        sampling=GreedySampling(),
        repair=GreedyRepair(),
        crossover=TwoPointCrossover(),
        mutation=BitflipMutation(),
        **kwargs,
    )


algorithms = {
    "NSGA2": lambda: make_algorithm(NSGA2, pop_size=POP_SIZE),
    "NSGA3": lambda: make_algorithm(NSGA3, ref_dirs=ref_dirs, pop_size=POP_SIZE),
    "SMSEMOA": lambda: make_algorithm(SMSEMOA, pop_size=POP_SIZE),
}

algo_names = [a.lower() for a in algorithms.keys()] + ["aco"]


# ---------------------------------------------------------------------------
# Écriture des fronts
# ---------------------------------------------------------------------------

def save_front(path, F):
    """Écrit un front pymoo (déjà en minimisation : profits négés)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if F is None:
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
    mood = sys.argv[1]
    assert mood in ["train", "val"], "usage : python calculate_ref_pareto_set.py train|val"
    # Tous les chemins relatifs (datasets, résultats) sont relatifs au dossier du problème
    os.chdir(WORK_DIR)
    instances = list_instances(mood)

    try:
        print("Exécution des algorithmes NSGA2, NSGA3 et SMS-EMOA sur les instances du dataset...")
        for algo_name, algo_factory in algorithms.items():
            for inst in instances:
                for seed in SEEDS:
                    algo = algo_factory()
                    print(f"\n=== {algo_name} | {inst['dataset']} | seed {seed} ===")
                    problem = MOMDKP(inst["dataset"])
                    res = minimize(problem, algo, ('n_gen', N_GEN), seed=seed, verbose=True)
                    save_front(os.path.join(inst["ref_dir"], f"pareto_front_{algo_name.lower()}_seed_{seed}.txt"), res.F)

        print("Lancement de l'ACO avec l'heuristique de base ...")
        compile(WORK_DIR, "WeightACO.c", ACO_EXE, write_seed_heuristic())
        for inst in instances:
            # WeightACO ouvre son fichier de résultats en mode ajout : on repart d'un fichier vide
            robust_remove(inst["aco_result"])
            run_aco(WORK_DIR, ACO_EXE, args=[inst["dataset"], inst["aco_result"]])
            extraire_pareto_sets(inst["aco_result"], inst["ref_dir"], N_OBJ)

        print("\nTous les algorithmes ont été exécutés avec succès. Concaténation des fronts de Pareto...")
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
        for inst in instances:
            robust_remove(inst["aco_result"])
