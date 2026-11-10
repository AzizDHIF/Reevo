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

def make_negative_pareto(filename):
    with open(filename, "r") as  f:
        lines = f.readlines()

    for i  in range(len(lines)):
        
        line=lines[i].strip().split()

        line = [str(-float(valeur)) for valeur in line]
        

        lines[i]=" ".join(line) + "\n"

    with open(filename, "w") as r:
        r.writelines(lines)
          
          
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

def run_aco(executable, args=[]):
    run_cmd = [f"./{executable}.exe"] + args
    print(f"Exécution : {' '.join(run_cmd)}")
    
    result = subprocess.run(run_cmd, cwd=WORK_DIR)  
    
    if result.returncode != 0:
        print(f"Erreur à l'exécution (code {result.returncode})")
        sys.exit(1)

def extraire_pareto_sets(fichier_entree, dossier_sortie,n_dim):
    import os

    os.makedirs(dossier_sortie, exist_ok=True)

    fichier_sortie = None
    compteur = 0

    with open(fichier_entree, 'r') as f:
        for ligne in f:
            ligne = ligne.strip()
            if not ligne:
                continue
            if ligne.startswith("mcycle"):
                if fichier_sortie:
                    fichier_sortie.close()
                compteur += 1
                chemin = os.path.join(dossier_sortie, f"pareto_front_aco_seed_{compteur}.txt")
                fichier_sortie = open(chemin, 'w')
                continue

            # Écrire uniquement les lignes de points (3 flottants)
            parties = ligne.split()
            if len(parties) == n_dim:
                try:
                    parties_negatives=[-1*float(x) for x in parties]
                    ligne_negative = "\t".join(str(v) for v in parties_negatives)

                    fichier_sortie.write(ligne_negative + "\n")
                except ValueError:
                    pass

    if fichier_sortie:
        fichier_sortie.close()

    print(f"{compteur} fichiers créés dans '{dossier_sortie}'")

def run_pareto_nrpa(dataset_info_name,dataset_info,seed,mood):
    subprocess.run(
    [
        r"C:\pareto-nrpa\env\Scripts\python.exe", r"C:\pareto-nrpa\run\main.py",
        "problem=mo_tsp",
        f"problem.n_cities={dataset_info['n_cities']}",
        f"problem.n_objectives={dataset_info['n_objectives']}",
        f"seed={dataset_info['seed']}",
        f"seed_search={seed}"
    ],
    check=True,
    cwd=HERE,
    )
    csv_to_pareto_txt(HERE / "runs" / "pareto_nrpa" / "results.csv", HERE / os.path.join(f"dataset\\mood_{mood}_dataset\\ref_{dataset_info_name}",f"pareto_front_pareto_nrpa_seed_{seed}.txt"))
    delete_folder(HERE / "runs" )
import shutil
def delete_folder(folder_path):
    if os.path.isdir(folder_path):
        shutil.rmtree(folder_path)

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




def append_pareto_to_res(pareto_file, res_file):
    with open(pareto_file, 'r') as f:
        lines = f.readlines()
    with open(res_file, 'a') as f:
        f.writelines(lines)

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


        print("Lancement pour le pareto_nrpa ...")
        for dataset_index  in train_dataset_config.keys(): 
            for seed in [1,2,3]: 
                    run_pareto_nrpa(dataset_index,train_dataset_config[dataset_index], seed=seed,mood="train")
   
        
        
        print("\nTous les algorithmes ont été exécutés avec succès. concaténation des fronts de pareto...")


        for i in train_dataset_config.keys():
                
                    for algo in ["nsga2", "nsga3","pareto_nrpa"]:
                        for seed in [1, 2, 3]:
                                
                                pareto_file = f"dataset\\mood_train_dataset\\ref_{i}\\pareto_front_{algo}_seed_{seed}.txt"
                                res_file = f"dataset\\mood_train_dataset\\ref_{i}\\final_pareto_file.txt"
                                append_pareto_to_res(pareto_file, res_file)

        


        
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


        print("Lancement pour le pareto_nrpa ...")
        for dataset_index  in val_dataset_config.keys(): 
            for seed in [1,2,3]: 
                    run_pareto_nrpa(dataset_index, val_dataset_config[dataset_index], seed=seed,mood="val")

        
        
        print("\nTous les algorithmes ont été exécutés avec succès. concaténation des fronts de pareto...")


        for i in val_dataset_config.keys():
                
                    for algo in ["nsga2", "nsga3","pareto_nrpa"]:
                        for seed in [1, 2, 3]:
                                
                                pareto_file = f"dataset\\mood_val_dataset\\ref_{i}\\pareto_front_{algo}_seed_{seed}.txt"
                                res_file = f"dataset\\mood_val_dataset\\ref_{i}\\final_pareto_file.txt"
                                append_pareto_to_res(pareto_file, res_file)

        


        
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
    