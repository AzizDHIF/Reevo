"""Construit les fronts de référence des instances bi-objectif du MO-TSP.

Front de référence = union non dominée des fronts obtenus par 5 algorithmes :
  - NSGA2, NSGA3, MOEA/D et SMS-EMOA (pymoo), sur les permutations (OX + inversion) ;
  - Pareto-NRPA avec l'heuristique de BASE (prompts/mo_tsp_pareto_nrpa/seed_func.txt).
Chaque algorithme est lancé avec les graines SEEDS (5 graines).

Pour que la référence soit solide :
  - budget élevé (POP_SIZE x N_GEN évaluations par exécution pymoo, NRPA_N_ITER itérations
    par niveau pour Pareto-NRPA) ;
  - chaque exécution pymoo garde une archive externe de TOUTES les solutions non dominées
    rencontrées, pas seulement la population finale (limitée à POP_SIZE points).

Usage (depuis n'importe quel dossier) :
    python calculate_ref_pareto_set.py train                 # tous les algorithmes
    python calculate_ref_pareto_set.py val
    python calculate_ref_pareto_set.py train smsemoa         # seulement les algorithmes nommés
    python calculate_ref_pareto_set.py val smsemoa
Avec des algorithmes nommés (parmi nsga2, nsga3, moead, smsemoa, pareto_nrpa), seuls ceux-là
sont relancés ; les fronts déjà calculés des autres algorithmes sont réutilisés tels quels,
puis le front de référence (final_pareto_file.txt et _dat) est reconstruit à partir des 5.
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from pymoo.config import Config
Config.warnings['not_compiled'] = False
from pymoo.algorithms.moo.moead import MOEAD
from pymoo.algorithms.moo.nsga2 import NSGA2
from pymoo.algorithms.moo.nsga3 import NSGA3
from pymoo.algorithms.moo.sms import SMSEMOA
from pymoo.core.callback import Callback
from pymoo.core.problem import ElementwiseProblem
from pymoo.decomposition.tchebicheff import Tchebicheff
from pymoo.operators.crossover.ox import OrderCrossover
from pymoo.operators.mutation.inversion import InversionMutation
from pymoo.operators.sampling.rnd import PermutationRandomSampling
from pymoo.optimize import minimize
from pymoo.util.ref_dirs import get_reference_directions

WORK_DIR = os.path.dirname(os.path.abspath(__file__))
HERE = Path(__file__).resolve().parent
N_OBJ = 2
NONDOMINATED_EXE = os.path.join(WORK_DIR, "nondominated.exe")

SEEDS = [1, 2, 3, 4, 5]

# --- Budget des algorithmes pymoo -------------------------------------------
POP_SIZE = 200
N_GEN = 4000                    # 800 000 évaluations par exécution
MOEAD_N_NEIGHBORS = 20          # T = 20, valeur de l'article original de MOEA/D

# --- Budget de Pareto-NRPA --------------------------------------------------
# Niveau 3 avec n_iter itérations par niveau : n_iter^3 descentes. eval.py utilise la
# configuration par défaut (n_iter = 30, soit 27 000 descentes) ; la référence en fait
# 40^3 = 64 000 (environ 2,4 fois plus).
NRPA_LEVEL = 3
NRPA_N_ITER = 40

train_dataset_config = {
    "dataset_0_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 1},
    "dataset_1_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 2},
    "dataset_2_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 3},
    "dataset_3_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 4},
    "dataset_4_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 5}}
val_dataset_config = {
    "dataset_0_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 6},
    "dataset_1_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 7},
    "dataset_2_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 8},
    "dataset_3_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 9},
    "dataset_4_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 10},
    "dataset_0_32_cities": {"n_cities": 32, "n_objectives": 2, "seed": 11},
    "dataset_1_32_cities": {"n_cities": 32, "n_objectives": 2, "seed": 12},
    "dataset_2_32_cities": {"n_cities": 32, "n_objectives": 2, "seed": 13},
    "dataset_3_32_cities": {"n_cities": 32, "n_objectives": 2, "seed": 14},
    "dataset_4_32_cities": {"n_cities": 32, "n_objectives": 2, "seed": 15}}


def delete_folder(folder_path):
    if os.path.isdir(folder_path):
        shutil.rmtree(folder_path)


# ---------------------------------------------------------------------------
# Pareto-NRPA avec l'heuristique de base
# ---------------------------------------------------------------------------

# Pareto-NRPA de référence : TOUJOURS avec l'heuristique de base (prompts/mo_tsp_pareto_nrpa/seed_func.txt).
# On ne lance jamais C:\pareto-nrpa directement : son search_spaces/bias.py est réécrit par
# eval.py (mode val) avec la meilleure heuristique trouvée par ReEvo.
PARETO_PY = r"C:\pareto-nrpa\env\Scripts\python.exe"
PARETO_SRC = Path(r"C:\pareto-nrpa")
REFERENCE_REPO = Path(r"C:\pareto-nrpa_workers") / "reference"   # copie dédiée au calcul des références
RUN_DIR = HERE / "run_reference"                                  # dossier de travail des exécutions
SEED_FUNC_FILE = HERE.parent.parent / "prompts" / "mo_tsp_pareto_nrpa" / "seed_func.txt"


def csv_to_pareto_txt(csv_path, txt_path=None):
    csv_path = Path(csv_path)
    if txt_path is None:
        txt_path = csv_path.with_suffix(".txt")

    df = pd.read_csv(csv_path)
    f_cols = [c for c in df.columns if c.startswith("F_")]

    with open(txt_path, "w") as f:
        for _, row in df[f_cols].iterrows():
            f.write(" ".join(repr(float(v)) for v in row) + "\n")

    print(f"{len(df)} points written to {txt_path}")
    return txt_path


def prepare_reference_repo():
    """(Re)crée une copie de Pareto-NRPA dont search_spaces/bias.py contient l'heuristique de base."""
    delete_folder(REFERENCE_REPO)
    REFERENCE_REPO.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(PARETO_SRC, REFERENCE_REPO,
                    ignore=shutil.ignore_patterns("env", ".git", "runs", "outputs", "__pycache__"))
    shutil.copyfile(SEED_FUNC_FILE, REFERENCE_REPO / "search_spaces" / "bias.py")
    print(f"Copie de Pareto-NRPA avec l'heuristique de base : {REFERENCE_REPO}")


def run_pareto_nrpa(dataset_info, seed, ref_dir):
    delete_folder(RUN_DIR)
    RUN_DIR.mkdir(parents=True)
    subprocess.run(
        [
            PARETO_PY, "-B", str(REFERENCE_REPO / "run" / "main.py"),
            "problem=mo_tsp",
            f"problem.n_cities={dataset_info['n_cities']}",
            f"problem.n_objectives={dataset_info['n_objectives']}",
            f"seed={dataset_info['seed']}",
            f"seed_search={seed}",
            f"search.level={NRPA_LEVEL}",
            f"search.n_iter={NRPA_N_ITER}",
        ],
        check=True,
        cwd=RUN_DIR,
    )
    csv_to_pareto_txt(RUN_DIR / "runs" / "pareto_nrpa" / "results.csv",
                      os.path.join(ref_dir, f"pareto_front_pareto_nrpa_seed_{seed}.txt"))
    # supprime aussi le dossier outputs/ créé par Hydra dans le dossier de travail
    delete_folder(RUN_DIR)


# ---------------------------------------------------------------------------
# Problème pymoo
# ---------------------------------------------------------------------------

class MO_TSP(ElementwiseProblem):

    def __init__(self, config):
        n_cities = config["n_cities"]
        n_objectives = config["n_objectives"]

        self.n_cities = n_cities
        self.n_objectives = n_objectives
        self.seed = config["seed"]

        # --- same instance generation as before ---
        self.coordinates = np.empty((n_objectives, n_cities, 2))
        self._generate_coordinates()
        self.distance_matrices = self._compute_distance_matrices()
        self.nadir = 0.52 * n_cities  # ~ cost of a random tour
        self._move_coder = lambda path, move: path[-1] * self.n_cities + move

        super().__init__(
            n_var=n_cities,
            n_obj=n_objectives,
            xl=0,
            xu=n_cities - 1,
            vtype=int,
        )

    # ------------------------------------------------------------------
    # Instance generation (unchanged)
    # ------------------------------------------------------------------
    def _generate_coordinates(self):
        rng = np.random.default_rng(self.seed)
        for obj in range(self.n_objectives):
            self.coordinates[obj] = rng.random((self.n_cities, 2))

    def _compute_distance_matrices(self):
        """Returns array of shape (n_objectives, n_cities, n_cities)."""
        dm = np.empty((self.n_objectives, self.n_cities, self.n_cities))
        for obj in range(self.n_objectives):
            c = self.coordinates[obj]
            dm[obj] = np.linalg.norm(c[:, np.newaxis] - c[np.newaxis, :], axis=-1)
        return dm

    # ------------------------------------------------------------------
    # pymoo evaluation (vectorized over the tour)
    # ------------------------------------------------------------------
    def _evaluate(self, x, out, *args, **kwargs):
        out["F"] = self.evaluate_path(x)

    # ------------------------------------------------------------------
    # Your old evaluation helpers (renamed / made array-friendly)
    # ------------------------------------------------------------------
    def evaluate_path(self, node):
        """Total closed-tour distance per objective.
        Accepts a list, a numpy array, or an object with a `.path` attribute."""
        path = np.asarray(node.path if hasattr(node, "path") else node, dtype=int)
        nxt = np.roll(path, -1)  # return to starting city
        return np.array([D[path, nxt].sum() for D in self.distance_matrices])

    def evaluate_partial(self, node):
        """Open-path distance per objective (no return to start)."""
        path = np.asarray(node.path if hasattr(node, "path") else node, dtype=int)
        return np.array(
            [D[path[:-1], path[1:]].sum() for D in self.distance_matrices]
        )

    # ------------------------------------------------------------------
    # Visualization (only change: uses evaluate_path)
    # ------------------------------------------------------------------
    def visualize(self, x, fig=None, ax=None, show=True, label=True):
        x = [int(i) for i in x]
        scores = self.evaluate_path(x)
        colors = ["tab:blue", "tab:orange", "tab:green", "tab:red", "tab:purple",
                  "tab:brown", "tab:pink", "tab:gray", "tab:olive", "tab:cyan"]

        with plt.style.context("ggplot"):
            if fig is None or ax is None:
                fig, ax = plt.subplots(1, self.n_objectives,
                                       figsize=(6 * self.n_objectives, 5))
                if self.n_objectives == 1:
                    ax = [ax]
                for n, color in zip(range(self.n_objectives), colors):
                    ax[n].set_title(f"Objective {n+1} | Path score: {scores[n]:.4f}")
                    ax[n].set_xlim(0, 1)
                    ax[n].set_ylim(0, 1)
                    for city in range(self.n_cities):
                        cx, cy = self.coordinates[n][city]
                        ax[n].scatter(cx, cy, s=25, c=color)
                        if label:
                            ax[n].annotate(str(city), xy=(cx + 0.01, cy + 0.01),
                                           fontsize=10, ha="center", va="center",
                                           color="black")
                    for i in range(len(x)):
                        a, b = x[i], x[(i + 1) % len(x)]
                        ax[n].plot((self.coordinates[n][a][0], self.coordinates[n][b][0]),
                                   (self.coordinates[n][a][1], self.coordinates[n][b][1]),
                                   linestyle="--", c=color)
            if show:
                plt.show()
            else:
                return fig, ax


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
    """Après chaque génération, ajoute à l'archive les solutions de la population."""

    def __init__(self):
        super().__init__()
        self.archive = np.empty((0, N_OBJ))

    def notify(self, algorithm):
        self.archive = update_archive(self.archive, algorithm.pop.get("F"))


# ---------------------------------------------------------------------------
# Algorithmes de l'état de l'art
# ---------------------------------------------------------------------------

# 2 objectifs : n_partitions = POP_SIZE - 1 donne POP_SIZE directions
ref_dirs = get_reference_directions("das-dennis", N_OBJ, n_partitions=POP_SIZE - 1)


def make_algorithm(algorithm_class, **kwargs):
    return algorithm_class(
        sampling=PermutationRandomSampling(),
        crossover=OrderCrossover(prob=0.9),
        mutation=InversionMutation(prob=1.0),
        **kwargs,
    )


algorithms = {
    "NSGA2": lambda: make_algorithm(NSGA2, pop_size=POP_SIZE, eliminate_duplicates=True),
    "NSGA3": lambda: make_algorithm(NSGA3, ref_dirs=ref_dirs, pop_size=POP_SIZE, eliminate_duplicates=True),
    # MOEA/D : population = nombre de directions ; décomposition de Tchebycheff
    # (Zhang & Li, IEEE TEVC 2007)
    "MOEAD": lambda: make_algorithm(MOEAD, ref_dirs=ref_dirs, n_neighbors=MOEAD_N_NEIGHBORS,
                                    decomposition=Tchebicheff()),
    # SMS-EMOA : sélection par contribution à l'hypervolume (Beume et al., EJOR 2007).
    # Version générationnelle de pymoo (POP_SIZE descendants par génération) plutôt que
    # stationnaire (1 descendant) : même budget d'évaluations que NSGA2/NSGA3, coût raisonnable.
    # Mêmes opérateurs de permutation (OX + inversion), doublons éliminés.
    "SMSEMOA": lambda: make_algorithm(SMSEMOA, pop_size=POP_SIZE, eliminate_duplicates=True),
}

algo_names = [a.lower() for a in algorithms.keys()] + ["pareto_nrpa"]


# ---------------------------------------------------------------------------
# Écriture des fronts
# ---------------------------------------------------------------------------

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

if __name__ == "__main__":
    usage = "usage : python calculate_ref_pareto_set.py train|val [" + "|".join(algo_names) + " ...]"
    assert len(sys.argv) >= 2 and sys.argv[1] in ["train", "val"], usage
    mood = sys.argv[1]
    # Algorithmes à (re)lancer : tous par défaut, sinon ceux nommés après train|val
    to_run = [a.lower() for a in sys.argv[2:]] or algo_names
    unknown = [a for a in to_run if a not in algo_names]
    assert not unknown, f"algorithme(s) inconnu(s) : {unknown}\n{usage}"
    # Tous les chemins relatifs (dataset\...) sont relatifs au dossier du problème
    os.chdir(WORK_DIR)
    dataset_config = train_dataset_config if mood == "train" else val_dataset_config
    ref_dirs_of = {name: f"dataset\\mood_{mood}_dataset\\ref_{name}" for name in dataset_config}

    pymoo_to_run = {name: algo for name, algo in algorithms.items() if name.lower() in to_run}
    print(f"Exécution de {', '.join(pymoo_to_run) or 'aucun algorithme pymoo'} (pop {POP_SIZE}, "
          f"{N_GEN} générations, graines {SEEDS}) sur les instances du dataset...")
    for algo_name, algo_factory in pymoo_to_run.items():
        for name, dataset_info in dataset_config.items():
            problem = MO_TSP(dataset_info)
            os.makedirs(ref_dirs_of[name], exist_ok=True)
            for seed in SEEDS:
                start = time.time()
                callback = ArchiveCallback()
                minimize(problem, algo_factory(), ('n_gen', N_GEN), seed=seed,
                         callback=callback, verbose=False)
                np.savetxt(os.path.join(ref_dirs_of[name], f"pareto_front_{algo_name.lower()}_seed_{seed}.txt"),
                           callback.archive, fmt="%.6f")
                print(f"{algo_name} | instance {name} | seed {seed} : "
                      f"{len(callback.archive)} points non dominés ({time.time() - start:.0f} s)")

    if "pareto_nrpa" in to_run:
        print(f"\nLancement de Pareto-NRPA avec l'heuristique de base (niveau {NRPA_LEVEL}, "
              f"n_iter {NRPA_N_ITER}, graines {SEEDS})...")
        prepare_reference_repo()
        try:
            for name, dataset_info in dataset_config.items():
                for seed in SEEDS:
                    run_pareto_nrpa(dataset_info, seed, ref_dirs_of[name])
        finally:
            delete_folder(RUN_DIR)
            delete_folder(REFERENCE_REPO)
    else:
        print("\nPareto-NRPA non relancé : réutilisation des fronts pareto_front_pareto_nrpa_seed_*.txt existants.")

    print(f"\nAlgorithmes exécutés : {', '.join(to_run)}. "
          f"Concaténation des fronts de Pareto des {len(algo_names)} algorithmes...")
    for name in dataset_config:
        pareto_files = [os.path.join(ref_dirs_of[name], f"pareto_front_{algo}_seed_{seed}.txt")
                        for algo in algo_names for seed in SEEDS]
        write_reference_union(pareto_files, os.path.join(ref_dirs_of[name], "final_pareto_file.txt"))

    print("\nFiltrage des solutions dominées avec nondominated.exe...")
    for name in dataset_config:
        run_nondominated(["--union", "--filter", os.path.join(ref_dirs_of[name], "final_pareto_file.txt")])

    print("\nVérification de la non-dominance des fronts filtrés...")
    for name in dataset_config:
        run_nondominated(["--verbose", os.path.join(ref_dirs_of[name], "final_pareto_file.txt_dat")])
