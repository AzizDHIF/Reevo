import numpy as np

from pymoo.config import Config
Config.warnings['not_compiled'] = False
import pandas as pd
from pymoo.core.problem import ElementwiseProblem
from pymoo.algorithms.moo.nsga2 import NSGA2
from pymoo.optimize import minimize

from pymoo.operators.sampling.rnd import BinaryRandomSampling
from pymoo.operators.crossover.pntx import TwoPointCrossover
from pymoo.operators.mutation.bitflip import BitflipMutation

import sys
import subprocess
import os 
WORK_DIR = os.path.dirname(os.path.abspath(__file__))
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent   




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

          
def read_instance(filename):

    with open(filename, "r") as f:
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



import shutil
def delete_folder(folder_path):
    if os.path.isdir(folder_path):
        shutil.rmtree(folder_path)


# Pareto-NRPA de référence : TOUJOURS avec l'heuristique de base (prompts/mo_tsp_pareto_nrpa/seed_func.txt).
# On ne lance jamais C:\pareto-nrpa directement : son search_spaces/bias.py est réécrit par
# eval.py (mode val) avec la meilleure heuristique trouvée par ReEvo.
PARETO_PY = r"C:\pareto-nrpa\env\Scripts\python.exe"
PARETO_SRC = Path(r"C:\pareto-nrpa")
REFERENCE_REPO = Path(r"C:\pareto-nrpa_workers") / "reference"   # copie dédiée au calcul des références
RUN_DIR = HERE / "run_reference"                                  # dossier de travail des exécutions
SEED_FUNC_FILE = HERE.parent.parent / "prompts" / "mo_tsp_pareto_nrpa" / "seed_func.txt"


def prepare_reference_repo():
    """(Re)crée une copie de Pareto-NRPA dont search_spaces/bias.py contient l'heuristique de base."""
    delete_folder(REFERENCE_REPO)
    REFERENCE_REPO.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(PARETO_SRC, REFERENCE_REPO,
                    ignore=shutil.ignore_patterns("env", ".git", "runs", "outputs", "__pycache__"))
    shutil.copyfile(SEED_FUNC_FILE, REFERENCE_REPO / "search_spaces" / "bias.py")
    print(f"Copie de Pareto-NRPA avec l'heuristique de base : {REFERENCE_REPO}")


def run_pareto_nrpa(dataset_info_name,dataset_info,seed,mood):
    delete_folder(RUN_DIR)
    RUN_DIR.mkdir(parents=True)
    subprocess.run(
    [
        PARETO_PY, "-B", str(REFERENCE_REPO / "run" / "main.py"),
        "problem=mo_tsp",
        f"problem.n_cities={dataset_info['n_cities']}",
        f"problem.n_objectives={dataset_info['n_objectives']}",
        f"seed={dataset_info['seed']}",
        f"seed_search={seed}"
    ],
    check=True,
    cwd=RUN_DIR,
    )
    csv_to_pareto_txt(RUN_DIR / "runs" / "pareto_nrpa" / "results.csv", HERE / os.path.join(f"dataset\\mood_{mood}_dataset\\ref_{dataset_info_name}",f"pareto_front_pareto_nrpa_seed_{seed}.txt"))
    # supprime aussi le dossier outputs/ créé par Hydra dans le dossier de travail
    delete_folder(RUN_DIR)

def delete_file(file_path):
    if os.path.isfile(file_path):
        os.remove(file_path)


import numpy as np
import matplotlib.pyplot as plt
from pymoo.core.problem import ElementwiseProblem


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

        F = []

        for k in range(self.n_obj):
            F.append(-np.sum(self.profits[k] * x))

        G = []

        for k in range(self.n_obj):
            G.append(
                np.sum(self.weights[k] * x)
                - self.capacities[k]
            )

        out["F"] = np.array(F)
        out["G"] = np.array(G)



from pymoo.algorithms.moo.nsga3 import NSGA3
from pymoo.util.ref_dirs import get_reference_directions
from pymoo.algorithms.moo.moead import MOEAD
from pymoo.util.ref_dirs import get_reference_directions




from pymoo.operators.sampling.rnd import PermutationRandomSampling
from pymoo.operators.crossover.ox import OrderCrossover
from pymoo.operators.mutation.inversion import InversionMutation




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

def not_n_valeurs_dans_ligne(filename,n):
   
    with open(filename, "r") as f:
        for ligne in f:
            valeurs = ligne.strip().split()
            if not valeurs:
                continue  # on ignore les lignes vides
            if len(valeurs) != n:
                return True
    return False

if __name__ == "__main__":
    
    POP = 100            
    N_GEN = 300
  

    ref_dirs = get_reference_directions("das-dennis", 2, n_partitions=POP - 1) 
   

    algorithms = {
        "NSGA2": lambda: NSGA2(
            pop_size=POP,
            sampling=PermutationRandomSampling(),
            crossover=OrderCrossover(prob=0.9),
            mutation=InversionMutation(prob=1.0),
            eliminate_duplicates=True,
        ),
        "NSGA3": lambda: NSGA3(
            ref_dirs=ref_dirs,          # pop_size defaults to len(ref_dirs)
            sampling=PermutationRandomSampling(),
            crossover=OrderCrossover(prob=0.9),
            mutation=InversionMutation(prob=1.0),
            eliminate_duplicates=True,
        ),
    }
    train_dataset_config={
            "dataset_0_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 1},
            "dataset_1_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 2},
            "dataset_2_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 3},
            "dataset_3_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 4},
            "dataset_4_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 5}}
    val_dataset_config={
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
    mood=sys.argv[1]
    assert mood in ["train", "val"], "usage : python calculate_ref_paret_set.py train|val"
    # Tous les chemins relatifs (dataset\...) sont relatifs au dossier du problème
    os.chdir(WORK_DIR)
    if mood=="train":

        print("Exécution des algorithmes NSGA2 et NSGA3 et Pareto_NRPA sur les instances du dataset...")
        for algo_name, algo_factory in algorithms.items():
            
            for i in train_dataset_config.keys():
                    for seed in [1, 2, 3]:
                        algo = algo_factory()

                        print(f"\n=== {algo.__class__.__name__} | instance {i} ==")

                        problem = MO_TSP(train_dataset_config[i])


                        res = minimize(
                            problem,
                            algo,
                            ('n_gen', N_GEN),
                            seed=seed,
                            verbose=False
                        )
                        os.makedirs(f"dataset\\mood_train_dataset\\ref_{i}", exist_ok=True)


                        np.savetxt(f"dataset\\mood_train_dataset\\ref_{i}\\pareto_front_{algo.__class__.__name__.lower()}_seed_{seed}.txt", res.F, fmt="%.6f")


        print("Lancement pour le pareto_nrpa (heuristique de base) ...")
        prepare_reference_repo()
        try:
            for dataset_index  in train_dataset_config.keys():
                for seed in [1,2,3]:
                        run_pareto_nrpa(dataset_index,train_dataset_config[dataset_index], seed=seed,mood="train")
        finally:
            delete_folder(RUN_DIR)
            delete_folder(REFERENCE_REPO)


        print("\nTous les algorithmes ont été exécutés avec succès. concaténation des fronts de pareto...")


        for i in train_dataset_config.keys():
            pareto_files = [f"dataset\\mood_train_dataset\\ref_{i}\\pareto_front_{algo}_seed_{seed}.txt"
                            for algo in ["nsga2", "nsga3", "pareto_nrpa"] for seed in [1, 2, 3]]
            write_reference_union(pareto_files, f"dataset\\mood_train_dataset\\ref_{i}\\final_pareto_file.txt")

        


        
        print("\nTous les front de pareto ont été concaténés. Exécution de l'outil nondominated.exe pour filtrer les solutions non dominées...")


        for i in train_dataset_config.keys():
            
                res_file = f"dataset\\mood_train_dataset\\ref_{i}\\final_pareto_file.txt"
                run_cmd = [
                "./nondominated.exe",
                "--union",
                "--filter",
                res_file]
                print(f"Exécution : {' '.join(run_cmd)}")
                
                result = subprocess.run(run_cmd, cwd=WORK_DIR)  
                
                if result.returncode != 0:
                    print(f"Erreur à l'exécution (code {result.returncode})")
                    sys.exit(1)

        print("\nToutes les solutions non dominées ont été filtrées avec succès. Vérification  de la non-dominance des solutions filtrées...")


        for i in train_dataset_config.keys():
                res_file = f"dataset\\mood_train_dataset\\ref_{i}\\final_pareto_file.txt_dat"
                run_cmd = [
                "./nondominated.exe",
                "--verbose",
                res_file]
                print(f"Exécution : {' '.join(run_cmd)}")
                
                result = subprocess.run(run_cmd, cwd=WORK_DIR)  
                
                if result.returncode != 0:
                    print(f"Erreur à l'exécution (code {result.returncode})")
                    sys.exit(1)
    
    elif mood=="val":
        print("Exécution des algorithmes NSGA2 et NSGA3 et Pareto_NRPA sur les instances du dataset...")
        for algo_name, algo_factory in algorithms.items():
            
            for i in val_dataset_config.keys():
                    for seed in [1, 2, 3]:
                        algo = algo_factory()

                        print(f"\n=== {algo.__class__.__name__} | instance {i} ==")

                        problem = MO_TSP(val_dataset_config[i])


                        res = minimize(problem, algo, ('n_gen', N_GEN), seed=seed, verbose=False)
                        os.makedirs(f"dataset\\mood_val_dataset\\ref_{i}", exist_ok=True)


                        np.savetxt(f"dataset\\mood_val_dataset\\ref_{i}\\pareto_front_{algo.__class__.__name__.lower()}_seed_{seed}.txt", res.F, fmt="%.6f")


        print("Lancement pour le pareto_nrpa (heuristique de base) ...")
        prepare_reference_repo()
        try:
            for dataset_index  in val_dataset_config.keys():
                for seed in [1,2,3]:
                        run_pareto_nrpa(dataset_index, val_dataset_config[dataset_index], seed=seed,mood="val")
        finally:
            delete_folder(RUN_DIR)
            delete_folder(REFERENCE_REPO)



        print("\nTous les algorithmes ont été exécutés avec succès. concaténation des fronts de pareto...")


        for i in val_dataset_config.keys():
            pareto_files = [f"dataset\\mood_val_dataset\\ref_{i}\\pareto_front_{algo}_seed_{seed}.txt"
                            for algo in ["nsga2", "nsga3", "pareto_nrpa"] for seed in [1, 2, 3]]
            write_reference_union(pareto_files, f"dataset\\mood_val_dataset\\ref_{i}\\final_pareto_file.txt")

        


        
        print("\nTous les front de pareto ont été concaténés. Exécution de l'outil nondominated.exe pour filtrer les solutions non dominées...")


        for i in val_dataset_config.keys():
            
                res_file = f"dataset\\mood_val_dataset\\ref_{i}\\final_pareto_file.txt"
                run_cmd = [
                "./nondominated.exe",
                "--union",
                "--filter",
                res_file]
                print(f"Exécution : {' '.join(run_cmd)}")
                
                result = subprocess.run(run_cmd, cwd=WORK_DIR)  
                
                if result.returncode != 0:
                    print(f"Erreur à l'exécution (code {result.returncode})")
                    sys.exit(1)

        print("\nToutes les solutions non dominées ont été filtrées avec succès. Vérification  de la non-dominance des solutions filtrées...")


        for i in val_dataset_config.keys():
                res_file = f"dataset\\mood_val_dataset\\ref_{i}\\final_pareto_file.txt_dat"
                run_cmd = [
                "./nondominated.exe",
                "--verbose",
                res_file]
                print(f"Exécution : {' '.join(run_cmd)}")
                
                result = subprocess.run(run_cmd, cwd=WORK_DIR)  
                
                if result.returncode != 0:
                    print(f"Erreur à l'exécution (code {result.returncode})")
                    sys.exit(1)
    