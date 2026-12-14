import subprocess
import logging
import re
import inspect
import shutil
import time
import os
import sys

import subprocess, logging, re, shutil, time, os, sys
from pathlib import Path
import hydra
import pandas as pd   

logging.basicConfig(level=logging.INFO)


func_name = None
func_signature = None
possible_func_names = None
coding_language = None
HEADER_RULES = {}
obj_type=None


C_HEADER_RULES = {
    'math.h': ['sqrt', 'pow', 'fabs', 'ceil', 'floor', 'fmod', 'exp', 'log',
               'log2', 'log10', 'sin', 'cos', 'tan', 'atan2', 'round', 'INFINITY', 'NAN'],
    'float.h': ['DBL_MAX', 'DBL_MIN', 'FLT_MAX', 'FLT_MIN', 'DBL_EPSILON', 'FLT_EPSILON'],
    'limits.h': ['INT_MAX', 'INT_MIN', 'UINT_MAX', 'LONG_MAX', 'LONG_MIN', 'CHAR_MAX'],
    'stdlib.h': ['malloc', 'calloc', 'realloc', 'free', 'rand', 'srand', 'abs', 'qsort', 'exit'],
    'string.h': ['memset', 'memcpy', 'strcpy', 'strncpy', 'strcmp', 'strncmp', 'strlen', 'strcat'],
    'stdio.h': ['printf', 'scanf', 'fprintf', 'sprintf', 'snprintf', 'fopen', 'fclose'],
    'stdbool.h': ['bool', 'true', 'false'],
    'stdint.h': ['int32_t', 'uint32_t', 'int64_t', 'uint64_t', 'int8_t', 'uint8_t'],
}

PYTHON_HEADER_RULES = {
    'import math': ['math'],
    'import numpy as np': ['np'],
    'import random': ['random'],
    'import itertools': ['itertools'],
    'import functools': ['functools'],
    'import heapq': ['heapq'],
    'import copy': ['copy'],
    'from math import inf': ['inf'],
    'from typing import List, Tuple, Dict, Optional': ['List', 'Tuple', 'Dict', 'Optional'],
}


def init_config(cfg):
    """À appeler une fois depuis main.py, avec la config Hydra."""
    global func_name, func_signature, possible_func_names, coding_language, HEADER_RULES, obj_type
    func_name = cfg.problem.func_name
    func_signature = cfg.problem.func_signature
    possible_func_names = cfg.problem.possible_func_names
    coding_language = cfg.problem.coding_language
    obj_type = cfg.problem.obj_type
    HEADER_RULES = C_HEADER_RULES if coding_language == "c" else PYTHON_HEADER_RULES
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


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

def kill_exe(exe_name):
    subprocess.run(["taskkill", "/F", "/T", "/IM", exe_name],
                   capture_output=True)

def kill_exe_in_dir(work_dir, name_pattern):
    """Tue uniquement les processus dont le nom correspond à name_pattern (joker * autorisé)
    ET dont l'exécutable se trouve dans work_dir.
    Contrairement à `taskkill /IM`, qui vise tous les processus de la machine portant ce nom,
    cela permet de lancer plusieurs problèmes (bi_mkp_aco, tri_mkp_aco, ...) en parallèle
    sans qu'un run tue les exécutables de l'autre."""
    folder = os.path.normpath(os.path.abspath(work_dir)).rstrip("\\") + "\\"
    ps_folder = folder.replace("'", "''")
    ps_pattern = name_pattern.replace("'", "''")
    ps_script = (
        "Get-CimInstance Win32_Process | Where-Object { "
        f"$_.Name -like '{ps_pattern}' -and $_.ExecutablePath -and "
        f"$_.ExecutablePath.StartsWith('{ps_folder}', [System.StringComparison]::OrdinalIgnoreCase) "
        "} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                   capture_output=True)

def print_hyperlink(path, text=None):
    """Print hyperlink to file or folder for convenient navigation"""
    # Format: \033]8;;file:///path/to/file\033\\text\033]8;;\033\\
    text = text or path
    full_path = f"file://{os.path.abspath(path)}"
    return f"\033]8;;{full_path}\033\\{text}\033]8;;\033\\"

def compile(WORK_DIR,c_file_name,exe_file_name):
    run_cmd = ["gcc", c_file_name, "gpt.c", "-o", exe_file_name]

    result=subprocess.run(run_cmd,cwd=WORK_DIR,encoding="utf-8", errors="replace")

    if result.returncode!=0:
        raise RuntimeError("Erreur de compilation")
    
def remove_empty_line(path_file_txt):
    """
    Supprime les lignes vides d'un fichier texte.
    """
    with open(path_file_txt, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    with open(path_file_txt, "w", encoding="utf-8") as f:
        for line in lines:
            if line.strip():  # conserve uniquement les lignes non vides
                f.write(line)

def run_aco(WORK_DIR,executable, args=[]):
    exe_path = os.path.join(WORK_DIR, f"{executable}.exe")  # défini EN PREMIER
    run_cmd = [exe_path] + args  # chemin absolu directement dans la commande
    
    try:
        result = subprocess.run(run_cmd, cwd=WORK_DIR, encoding="utf-8", errors="replace")
    except FileNotFoundError as e:
        print(f"[ERREUR] FileNotFoundError : {e}")
        raise

    if result.returncode != 0:
        print(f"Erreur à l'exécution (code {result.returncode})")
        sys.exit(1)
def sweep(work_dir):
    
        kill_exe_in_dir(work_dir, "WeightACO_*.exe")   # seulement les exe de CE problème
        for p in glob.glob(os.path.join(work_dir, "results_individual_*")):
            robust_remove(p)
        for p in glob.glob(os.path.join(work_dir, "WeightACO_*.exe")):
            robust_remove(p)
        for p in glob.glob(os.path.join(work_dir, "results_val_dataset_*.txt")):
            robust_remove(p)
        robust_remove(os.path.join(work_dir, "pareto_set_val"))
 
def extraire_pareto_sets(fichier_entree, dossier_sortie,n_dim,obj_type):
    import os

    os.makedirs(dossier_sortie, exist_ok=True)

    fichier_sortie = None
    compteur = 0

    with open(fichier_entree, 'r', encoding='utf-8', errors='replace') as f:
        for ligne in f:
            ligne = ligne.strip()
            if not ligne:
                continue

            if ligne.startswith("mcycle"):
                if fichier_sortie:
                    fichier_sortie.close()
                compteur += 1
                chemin = os.path.join(dossier_sortie, f"pareto_{compteur}.txt")
                fichier_sortie = open(chemin, 'w', encoding='utf-8')
                continue

            
            parties = ligne.split()
            if len(parties) == n_dim:
                try:
                    if obj_type=="min":
                        parties_negatives=[float(x) for x in parties]
                    else:
                        parties_negatives=[-1*float(x) for x in parties]
                    ligne_negative = "\t".join(str(v) for v in parties_negatives)

                    fichier_sortie.write(ligne_negative + "\n")
                except ValueError:
                    pass

    if fichier_sortie:
        fichier_sortie.close()

    print(f"{compteur} fichiers créés dans '{dossier_sortie}'")


def filter_code(code_string):
    if coding_language == "c":
        
        """Remove lines containing signature and include statements."""
        lines = code_string.split('\n')
        lines=[l.strip() for l in lines]
        filtered_lines = []

        # Enlever les includes
        lines = [line for line in lines if not line.startswith('#include')]

        # Trouver la première accolade et garder tout ce qui est après
        first_brace = None
        for i, line in enumerate(lines):
            if '{' in line:
                # Tronquer la ligne pour commencer au '{'
                lines[i] = line[line.index('{'):]
                first_brace = i
                break
        
        if first_brace is not None:
            filtered_lines = lines[first_brace:]

        return '\n'.join(filtered_lines)

    if coding_language == "python":
        """Remove the signature and import statements, keeping the indentation of the body."""
        lines = code_string.split('\n')

        # Enlever les imports de premier niveau (l'indentation est conservée : elle est significative en Python)
        lines = [line for line in lines if not (line.startswith('import ') or line.startswith('from '))]

        # Trouver la signature (def de premier niveau, éventuellement sur plusieurs lignes)
        # et garder uniquement ce qui suit sa dernière ligne (celle qui se termine par ':')
        body_start = None
        for i, line in enumerate(lines):
            if line.startswith('def '):
                for j in range(i, len(lines)):
                    if lines[j].split('#')[0].rstrip().endswith(':'):
                        body_start = j + 1
                        break
                break

        filtered_lines = lines[body_start:] if body_start is not None else lines

        return '\n'.join(filtered_lines).strip('\n')



def concatenate_pareto_sets(WORK_DIR,pareto_dir,nb_pareto_files):
    executable=os.path.join(WORK_DIR,"nondominated")
    result_file = os.path.join(pareto_dir, "final_pareto.txt")

    with open(result_file, "w", encoding='utf-8') as out:
        for j in range(1, nb_pareto_files+1):
            pareto_file = os.path.join(pareto_dir, f"pareto_{j}.txt")

            with open(pareto_file, "r", encoding='utf-8', errors='replace') as f:
                if j==10:
                 out.write(f.read())
                else:
                    out.write(f.read())
                    out.write("\n")
    
    remove_empty_line(result_file)


    run_cmd_filtrage = [
        f"{executable}.exe",
        
        "--filter",
        result_file
    ]

    print("Exécution :", " ".join(run_cmd_filtrage))

    result_filtrage = subprocess.run(
        run_cmd_filtrage,
        cwd=WORK_DIR,
        encoding="utf-8",
        errors="replace"
    )

    if result_filtrage.returncode != 0:
        print(f"Erreur à l'exécution (code {result_filtrage.returncode})")
        sys.exit(1)




def get_profits_range(dataset_path):
    
    
    
    
    with open(dataset_path, "r", encoding="utf-8", errors="replace") as f:
        l=f.readline().strip().split()
        n_dim=int(l[0])
        n_items=int(l[1])
        
    
        max_profits = n_dim*[""]
        min_profits = n_dim*[""]
        etendu_profits=n_dim*[""]

        for index_dim in range(n_dim):

            f.readline() #skip the capacity line
            profits=[]
            for item in range(n_items):
                    
                f.readline() #skip line with item index
                f.readline() #skip weight
                profits.append(float(f.readline().strip()))
            max_profits[index_dim]=max(profits)
            min_profits[index_dim]=min(profits)
            etendu_profits[index_dim]=max(profits) -min(profits)
    
    return max_profits,min_profits,etendu_profits


            


def calculate_meanHypervolume(WORK_DIR,files):
    
    mean=0
    

    for pareto_file in files:
        if fichier_vide_ou_une_ligne(pareto_file):
            raise ValueError(f"Front invalide (<2 points) pour {pareto_file} ")

            
        
        print("Exécution :", " ".join([os.path.join(WORK_DIR,"hv.exe"), pareto_file,]))

        result_hv = subprocess.run(
            [os.path.join(WORK_DIR,"hv.exe"), pareto_file],
            cwd=WORK_DIR,
            capture_output=True,
            text=True, encoding="utf-8", errors="replace")
        
      
        print(f"Résultat de l'hypervolume pour {pareto_file} : {result_hv.stdout}")


        try:

            mean=mean+float(result_hv.stdout)            
        except ValueError:
            
            print(f"Erreur de conversion pour {pareto_file} : '{result_hv.stdout.strip()}' n'est pas un nombre valide.")
            raise ValueError(f"Erreur de conversion pour {pareto_file} : '{result_hv.stdout.strip()}' n'est pas un nombre valide.")
    
    mean=mean/len(files)
    
    return mean

def calculate_meanEpsilon(WORK_DIR,files, pareto_ref_files):
    if len(files) != len(pareto_ref_files):
        raise ValueError(f"{len(files)} fronts candidats pour {len(pareto_ref_files)} fronts de référence")
    
    mean=0
  
    for pareto_file, pareto_ref  in zip(files,pareto_ref_files):
        
        
        run_cmd_ep = [
            os.path.join(WORK_DIR,"epsilon.exe"),
            "--reference",
            pareto_ref,
            pareto_file
        ]

        print("Exécution :", " ".join(run_cmd_ep))

        result_ep = subprocess.run(
            run_cmd_ep,
            cwd=WORK_DIR,
            capture_output=True,
            text=True, encoding="utf-8", errors="replace")
        
        print(f"Résultat de l'epsilon pour {pareto_file} : {result_ep.stdout}")
        try:
          
          epsilon = float(result_ep.stdout.strip())
          mean=mean+epsilon
        except ValueError:
            print(f"returncode: {result_ep.returncode}")
            print(f"stdout: '{result_ep.stdout}'")
            print(f"stderr: '{result_ep.stderr}'")
            print(f"Erreur de conversion pour {pareto_file} : '{result_ep.stdout.strip()}' n'est pas un nombre valide.")
            raise ValueError(f"Erreur de conversion pour {pareto_file} : '{result_ep.stdout.strip()}' n'est pas un nombre valide.")
    
    mean=mean/len(files)


    return mean


def read_front(front_file):
    """Lit un front (un point par ligne, coordonnées séparées par des blancs)."""
    points = []
    with open(front_file, "r", encoding="utf-8", errors="replace") as f:
        for ligne in f:
            parties = ligne.split()
            if parties:
                points.append([float(x) for x in parties])
    if not points:
        raise ValueError(f"Front vide : {front_file}")
    n_dim = len(points[0])
    if any(len(p) != n_dim for p in points):
        raise ValueError(f"Nombre de coordonnées incohérent dans {front_file}")
    return points


def compute_reference_point(ref_front_file, offset=0.1):
    """Point de référence d'une instance, calculé sur le front de référence
    (espace de minimisation) : max + offset*(max - min) par coordonnée."""
    points = read_front(ref_front_file)
    ref_point = []
    for k in range(len(points[0])):
        col = [p[k] for p in points]
        mx, mn = max(col), min(col)
        if mx == mn:
            raise ValueError(f"Étendue nulle sur l'objectif {k} dans {ref_front_file} : point de référence dégénéré")
        ref_point.append(mx + offset * (mx - mn))
    return ref_point


def calculate_hypervolume_with_ref(WORK_DIR, pareto_file, ref_point):
    """HV de pareto_file avec un point de référence imposé (hv.exe -r).
    Renvoie 0.0 si aucun point ne domine strictement la référence."""
    ref_str = " ".join(repr(float(v)) for v in ref_point)
    cmd = [os.path.join(WORK_DIR, "hv.exe"), f"--reference={ref_str}", pareto_file]
    print("Exécution :", " ".join(cmd))
    result = subprocess.run(cmd, cwd=WORK_DIR, capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        if "none of the points strictly dominates the reference point" in result.stderr:
            print(f"Aucun point de {pareto_file} ne domine la référence : HV = 0")
            return 0.0
        raise RuntimeError(f"hv.exe a échoué (code {result.returncode}) pour {pareto_file} : {result.stderr.strip()}")
    valeurs = result.stdout.split()
    if len(valeurs) != 1:
        raise ValueError(f"hv.exe a renvoyé {len(valeurs)} valeurs pour {pareto_file} (plusieurs ensembles ?) : '{result.stdout.strip()}'")
    return float(valeurs[0])


def calculate_meanNormalizedHypervolume(WORK_DIR, files, pareto_ref_files):
    """Moyenne de HV(front candidat) / HV(front de référence), les deux calculés
    avec le même point de référence, propre à chaque instance."""
    if len(files) != len(pareto_ref_files):
        raise ValueError(f"{len(files)} fronts candidats pour {len(pareto_ref_files)} fronts de référence")
    total = 0.0
    for pareto_file, ref_file in zip(files, pareto_ref_files):
        read_front(pareto_file)  # lève une erreur si le front candidat est vide
        ref_point = compute_reference_point(ref_file)
        hv_ref = calculate_hypervolume_with_ref(WORK_DIR, ref_file, ref_point)
        hv_cand = calculate_hypervolume_with_ref(WORK_DIR, pareto_file, ref_point)
        nhv = hv_cand / hv_ref
        print(f"HV normalisé pour {pareto_file} : {hv_cand} / {hv_ref} = {nhv}  (ref = {ref_point})")
        total += nhv
    return total / len(files)


def calculate_meanHypervolumes(WORK_DIR, files, pareto_ref_files, with_normalized=True):
    """HV brut (non normalisé) de chaque front candidat, avec le point de référence propre
    à chaque instance (calculé sur son front de référence, comme pour l'HV normalisé).

    Renvoie (moyenne des HV bruts, moyenne des HV normalisés).
    Si with_normalized=False (mode train), l'HV du front de référence n'est pas calculé,
    seul l'HV brut est affiché, et la moyenne normalisée renvoyée vaut None."""
    if len(files) != len(pareto_ref_files):
        raise ValueError(f"{len(files)} fronts candidats pour {len(pareto_ref_files)} fronts de référence")
    total_raw, total_norm = 0.0, 0.0
    for pareto_file, ref_file in zip(files, pareto_ref_files):
        read_front(pareto_file)  # lève une erreur si le front candidat est vide
        ref_point = compute_reference_point(ref_file)
        hv_cand = calculate_hypervolume_with_ref(WORK_DIR, pareto_file, ref_point)
        total_raw += hv_cand
        if with_normalized:
            hv_ref = calculate_hypervolume_with_ref(WORK_DIR, ref_file, ref_point)
            nhv = hv_cand / hv_ref
            total_norm += nhv
            print(f"HV pour {pareto_file} : {hv_cand} | HV normalisé : {hv_cand} / {hv_ref} = {nhv}  (ref = {ref_point})")
        else:
            print(f"HV pour {pareto_file} : {hv_cand}  (ref = {ref_point})")
    mean_norm = total_norm / len(files) if with_normalized else None
    return total_raw / len(files), mean_norm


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
PARETO_PY = r"C:\pareto-nrpa\env\Scripts\python.exe"
PARETO_SRC = Path(r"C:\pareto-nrpa")
WORKERS_ROOT = Path(r"C:\pareto-nrpa_workers")

def prepare_worker_repo(worker_id):
    dst = WORKERS_ROOT / f"w{worker_id}"
    if not dst.exists():
        WORKERS_ROOT.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            PARETO_SRC, dst,
            ignore=shutil.ignore_patterns("env", ".git", "runs", "outputs", "__pycache__"),
        )
    return dst

def delete_worker_repo(worker_id):
    dst = WORKERS_ROOT / f"w{worker_id}"
    robust_remove(dst)


def run_pareto_nrpa(run_dir, repo_dir, path_pareto_dir, dataset_info, search_seed):
    run_dir, repo_dir = Path(run_dir), Path(repo_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [PARETO_PY, "-B", str(repo_dir / "run" / "main.py"),
         "problem=mo_tsp",
         f"problem.n_cities={dataset_info['n_cities']}",
         f"problem.n_objectives={dataset_info['n_objectives']}",
         f"seed={dataset_info['seed']}",
         f"seed_search={search_seed}"],
        check=True,
        cwd=run_dir,
    )
    csv_to_pareto_txt(run_dir / "runs" / "pareto_nrpa" / "results.csv",
                      Path(path_pareto_dir) / f"pareto_{search_seed}.txt")
    robust_remove(run_dir / "runs")

def classical_run_pareto_nrpa(HERE,path_pareto_dir,dataset_info,search_seed): #run_pareto_nrpa but without worker repo

    

    subprocess.run(
    [
        r"C:\pareto-nrpa\env\Scripts\python.exe", r"C:\pareto-nrpa\run\main.py",
        "problem=mo_tsp",
        f"problem.n_cities={dataset_info['n_cities']}",
        f"problem.n_objectives={dataset_info['n_objectives']}",
        f"seed={dataset_info['seed']}",
        f"seed_search={search_seed}"
    ],
    check=True,
    cwd=HERE,
    )
    csv_to_pareto_txt(Path(HERE) / "runs" / "pareto_nrpa" / "results.csv", Path(path_pareto_dir) / f"pareto_{search_seed}.txt")
    robust_remove(HERE / "runs" )


def vider_dossier(dossier_path):
    """Vide un dossier de tout son contenu (fichiers et sous-dossiers) sans le supprimer lui-même."""
    if not os.path.isdir(dossier_path):
        return  # le dossier n'existe pas, rien à faire

    for nom in os.listdir(dossier_path):
        chemin = os.path.join(dossier_path, nom)
        try:
            if os.path.isfile(chemin) or os.path.islink(chemin):
                os.remove(chemin)
            elif os.path.isdir(chemin):
                shutil.rmtree(chemin)
        except Exception as e:
            print(f"Impossible de supprimer {chemin} : {e}")



def fichier_vide_ou_une_ligne(chemin_fichier):
    """
    Retourne True si le fichier ne contient aucune ligne ou une seule ligne,
    False sinon.
    """
    with open(chemin_fichier, 'r', encoding='utf-8', errors='replace') as f:
        lignes = [ligne for ligne in f if ligne.strip()]  # ignore les lignes vides
    return len(lignes) <= 1


import shutil

def copy_folder_to_run_dir(source_dir: str, dest_dir: Path, folder_name: str = None) -> Path:
    """Copie un dossier local (et son contenu) vers le dossier de l'exécution en cours."""
    source_dir = Path(source_dir)
    if folder_name is None:
        folder_name = source_dir.name
    dest_path = dest_dir / folder_name

    shutil.copytree(source_dir, dest_path, dirs_exist_ok=True)
    logging.info(f"Dossier copié: {print_hyperlink(dest_path)}")
    return dest_path



def rename_heuristic(content: str) -> str:
    

    # Pattern qui matche n'importe quel nom de la liste
    pattern = r'\b(' + '|'.join(re.escape(name) for name in possible_func_names) + r')\b'

    new_content, count = re.subn(pattern, func_name, content)
    if count == 0:
        raise ValueError(
            f"Aucun nom de fonction parmi {possible_func_names} trouvé dans le contenu fourni"
        )

    

    return new_content
def init_client(cfg):
    global client
    if cfg.get("model", None): # for compatibility
        model: str = cfg.get("model")
        temperature: float = cfg.get("temperature", 1.0)
        if model.startswith("gpt"):
            from utils.llm_client.openai import OpenAIClient
            client = OpenAIClient(model, temperature)
        elif cfg.model.startswith("GLM"):
            from utils.llm_client.zhipuai import ZhipuAIClient
            client = ZhipuAIClient(model, temperature)
        else: # fall back to Llama API
            from utils.llm_client.llama_api import LlamaAPIClient
            client = LlamaAPIClient(model, temperature)
    else:
        client = hydra.utils.instantiate(cfg.llm_client)
    return client
    
import glob


def cleanup_individual(work_dir,response_id):
    
    exe = f"WeightACO_train_100items_results_individual_{response_id}.exe"
    kill_exe_in_dir(work_dir, exe)   # même nom dans bi/tri : ne tuer que celui de ce problème
    robust_remove(os.path.join(work_dir, exe))
    robust_remove(os.path.join(work_dir, f"results_individual_{response_id}"))
def file_to_string(filename):
    with open(filename, 'r', encoding="utf-8", errors="replace") as file:
        return file.read()
    
    
def print_hyperlink(path, text=None):
    """Print hyperlink to file or folder for convenient navigation"""
    # Format: \033]8;;file:///path/to/file\033\\text\033]8;;\033\\
    text = text or path
    full_path = f"file://{os.path.abspath(path)}"
    return f"\033]8;;{full_path}\033\\{text}\033]8;;\033\\"


def filter_traceback(s):
    lines = s.split('\n')
    filtered_lines = []
    for i, line in enumerate(lines):
        if line.startswith('Traceback'):
            for j in range(i, len(lines)):
                if "Set the environment variable HYDRA_FULL_ERROR=1" in lines[j]:
                    break
                filtered_lines.append(lines[j])
            return '\n'.join(filtered_lines)
    return ''  # Return an empty string if no Traceback is found

def block_until_running(stdout_filepath, log_status=False, iter_num=-1, response_id=-1):
    # Ensure that the evaluation has started before moving on
    
    while True:
        log = file_to_string(stdout_filepath)

       
        if "[*] Running Pareto-NRPA on training datasets..." in log or "[*] Running ACO on training datasets..." in log:
    
            if log_status and "Traceback" in log:
                logging.info(f"Iteration {iter_num}: Code Run {response_id} execution error!")
            else:
                logging.info(f"Iteration {iter_num}: Code Run {response_id} started")
            break
        if "Traceback" in log:
            logging.warning(
                f"Iteration {iter_num}: Code Run {response_id} crashed early!  "
            )
            break
        time.sleep(1)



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

def kill_exe(exe_name):
    subprocess.run(["taskkill", "/F", "/T", "/IM", exe_name],
                   capture_output=True)





def extract_code_from_generator(coding_language,content):
    assert coding_language in ["c", "python"], "coding_language must be 'c' or 'python'"
    if coding_language=="c":

        """Extract C heuristic function from the response of the code generator."""
        
        # 1. Cherche dans un bloc ```c ... ```
        pattern_code = r'```c(.*?)```'
        code_string = re.search(pattern_code, content, re.DOTALL)
        code_string = code_string.group(1).strip() if code_string is not None else None
        code_string = rename_heuristic(code_string) if code_string is not None else None
        if code_string is None:
            # 2. Cherche la signature de la fonction directement dans le contenu
            lines = content.split('\n')
            lines=[l.strip() for l in lines]
            start = None
            brace_count = 0
            end = None

            for i, line in enumerate(lines):
                # Détecte le début de la fonction via sa signature
                if func_signature in line:
                    start = i
                
                # Compte les accolades pour trouver la fin du bloc
                if start is not None:
                    brace_count += line.count('{') - line.count('}')
                    if brace_count == 0 and '{' in '\n'.join(lines[start:i+1]):
                        end = i
                        break

            if start is not None and end is not None:
                code_string = '\n'.join(lines[start:end+1])

        if code_string is None:
            return None

        # 3. Ajoute les includes nécessaires (détection par mot entier, pas substring)
        needed_headers = []
        for header, symbols in HEADER_RULES.items():
            for symbol in symbols:
                if re.search(r'\b' + re.escape(symbol) + r'\b', code_string):
                    needed_headers.append(header)
                    break  # un seul symbole trouvé suffit pour ajouter ce header

        includes = '\n'.join(f'#include <{h}>' for h in needed_headers)
        code_string =  (includes + '\n' if includes else '') + code_string
        
        if '#include "HBACO.h"\n' not in code_string:
            code_string = '#include "HBACO.h"\n' + code_string
        return code_string
    
    if coding_language == "python":

        """Extract Python heuristic function from the response of the code generator."""

        # 1. Search for a function inside a ```python ... ``` or ```py ... ``` code block
        pattern_code = r'```python(.*?)```'
        code_match = re.search(pattern_code, content, re.DOTALL)

        code_string = code_match.group(1).strip() if code_match is not None else None
        code_string = rename_heuristic(code_string) if code_string is not None else None

        if code_string is None:

            # 2. Search for the function signature directly in the content
            lines = content.split('\n')

            start = None
            end = None

            for i, line in enumerate(lines):

                # Detect the beginning of the heuristic function
                if func_signature in line:
                    start = i
                    break

            if start is not None:

                # 3. Extract the complete function using indentation
                base_indent = len(lines[start]) - len(lines[start].lstrip())

                for i in range(start + 1, len(lines)):

                    line = lines[i]

                    # Ignore empty lines
                    if not line.strip():
                        continue

                    current_indent = len(line) - len(line.lstrip())

                    # A non-empty line with indentation <= base indentation
                    # indicates the end of the function
                    if current_indent <= base_indent:
                        end = i - 1
                        break

                if end is None:
                    end = len(lines) - 1

                code_string = '\n'.join(lines[start:end+1]).strip()
                code_string = rename_heuristic(code_string)

        if code_string is None:
                    return None
        # 4. Ajoute les imports nécessaires (détection par mot entier)
        
        needed_headers = []
        for header_line, symbols in HEADER_RULES.items():
            # n'ajoute pas l'import s'il est déjà présent dans le code
            if header_line in code_string:
                continue
            for symbol in symbols:
                if re.search(r'\b' + re.escape(symbol) + r'\b', code_string):
                    needed_headers.append(header_line)
                    break  # un seul symbole trouvé suffit pour ajouter cet import

        imports = '\n'.join(needed_headers)
        code_string = (imports + '\n\n' if imports else '') + code_string


      

        return code_string



def get_last_n_lines(file_path,nb_lines):
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    return [line.rstrip("\n") for line in lines[-nb_lines:]]

import re
import matplotlib.pyplot as plt

import re
import numpy as np
import matplotlib.pyplot as plt

def plot_results_different_algos(results_by_algo):
    """
    results_by_algo : dictionnaire
        clé   = nom de l'algo (str)
        valeur = liste de chaînes contenant les moyennes
    """

    dataset_labels = ["dataset_100 items", "dataset_300 items"]

    def extract_values(lines):
        hv_100 = hv_300 = eps_100 = eps_300 = None

        for line in lines:
            match = re.search(
                r'Average for hypervolume for dataset (\d+) items:\s*([0-9.eE+-]+)',
                line
            )
            if match:
                items = int(match.group(1))
                value = float(match.group(2))
                if items == 100:
                    hv_100 = value
                elif items == 300:
                    hv_300 = value

            match = re.search(
                r'Average for epsilon for dataset (\d+) items:\s*([0-9.eE+-]+)',
                line
            )
            if match:
                items = int(match.group(1))
                value = float(match.group(2))
                if items == 100:
                    eps_100 = value
                elif items == 300:
                    eps_300 = value

        return hv_100, hv_300, eps_100, eps_300

    # Une couleur différente par algo
    color_cycle = plt.rcParams['axes.prop_cycle'].by_key()['color']
    colors = {
        algo_name: color_cycle[i % len(color_cycle)]
        for i, algo_name in enumerate(results_by_algo.keys())
    }

    def make_plot(metric, ylabel, title):
        plt.figure(figsize=(10, 6))

        n_algos = len(results_by_algo)
        x = np.arange(len(dataset_labels))      # positions des groupes
        bar_width = 0.8 / n_algos               # largeur d'une barre

        for i, (algo_name, lines) in enumerate(results_by_algo.items()):
            hv_100, hv_300, eps_100, eps_300 = extract_values(lines)

            if metric == "hypervolume":
                values = [hv_100, hv_300]
            else:
                values = [eps_100, eps_300]

            # None -> NaN pour ne pas faire planter plt.bar si une valeur manque
            values = [np.nan if v is None else v for v in values]

            # Décalage pour centrer le groupe de barres sur chaque dataset
            offset = (i - (n_algos - 1) / 2) * bar_width

            plt.bar(
                x + offset,
                values,
                width=bar_width,
                color=colors[algo_name],
                label=algo_name
            )

        plt.xticks(x, dataset_labels)
        plt.xlabel("Dataset")
        plt.ylabel(ylabel)
        plt.title(title)
        plt.grid(True, axis="y", alpha=0.3)
        plt.gca().set_axisbelow(True)

        plt.legend(loc="center left", bbox_to_anchor=(1.02, 0.5))
        plt.tight_layout()
        plt.show()

    make_plot("hypervolume", "Hypervolume", "Hypervolume across algorithms")
    make_plot("epsilon", "Epsilon", "Epsilon across algorithms")
def plot_results(results):
    """
    results : dictionnaire
        clé   = nombre d'itérations (int)
        valeur = liste de chaînes contenant les moyennes
    """

    hypervolume_100 = []
    hypervolume_300 = []
    epsilon_100 = []
    epsilon_300 = []

    iterations = sorted(results.keys())

    for iteration in iterations:
        lines = results[iteration]

        hv_100 = hv_300 = eps_100 = eps_300 = None

        for line in lines:

            # Hypervolume
            match = re.search(
                r'Average for hypervolume for dataset (\d+) items:\s*([0-9.eE+-]+)',
                line
            )

            if match:
                items = int(match.group(1))
                value = float(match.group(2))

                if items == 100:
                    hv_100 = value
                elif items == 300:
                    hv_300 = value

            # Epsilon
            match = re.search(
                r'Average for epsilon for dataset (\d+) items:\s*([0-9.eE+-]+)',
                line
            )

            if match:
                items = int(match.group(1))
                value = float(match.group(2))

                if items == 100:
                    eps_100 = value
                elif items == 300:
                    eps_300 = value

        hypervolume_100.append(hv_100)
        hypervolume_300.append(hv_300)
        epsilon_100.append(eps_100)
        epsilon_300.append(eps_300)

    # --------------------------------------------------
    # Fonction pour régler automatiquement l'axe Y
    # --------------------------------------------------

    def set_y_scale(values):
        valid_values = [v for v in values if v is not None]

        if not valid_values:
            return

        min_value = min(valid_values)
        max_value = max(valid_values)

        # Cas où toutes les valeurs sont identiques
        if min_value == max_value:
            margin = abs(min_value) * 0.1

            if margin == 0:
                margin = 1

        else:
            margin = (max_value - min_value) * 0.1

        plt.ylim(
            min_value - margin,
            max_value + margin
        )

    # ==================================================
    # 1. Hypervolume - 100 items
    # ==================================================

    plt.figure(figsize=(10, 6))

    plt.plot(
        iterations,
        hypervolume_100,
        marker="o"
    )

    plt.xlabel("Nombre maximal d'évaluations")
    plt.ylabel("Hypervolume")
    plt.title("Hypervolume - Dataset 100 items")

    set_y_scale(hypervolume_100)

    plt.grid(True)
    plt.tight_layout()
    plt.show()

    # ==================================================
    # 2. Hypervolume - 300 items
    # ==================================================

    plt.figure(figsize=(10, 6))

    plt.plot(
        iterations,
        hypervolume_300,
        marker="o"
    )

    plt.xlabel("Nombre maximal d'évaluations")
    plt.ylabel("Hypervolume")
    plt.title("Hypervolume - Dataset 300 items")

    set_y_scale(hypervolume_300)

    plt.grid(True)
    plt.tight_layout()
    plt.show()

    # ==================================================
    # 3. Epsilon - 100 items
    # ==================================================

    plt.figure(figsize=(10, 6))

    plt.plot(
        iterations,
        epsilon_100,
        marker="o"
    )

    plt.xlabel("Nombre maximal d'évaluations")
    plt.ylabel("Epsilon")
    plt.title("Epsilon - Dataset 100 items")

    set_y_scale(epsilon_100)

    plt.grid(True)
    plt.tight_layout()
    plt.show()

    # ==================================================
    # 4. Epsilon - 300 items
    # ==================================================

    plt.figure(figsize=(10, 6))

    plt.plot(
        iterations,
        epsilon_300,
        marker="o"
    )

    plt.xlabel("Nombre maximal d'évaluations")
    plt.ylabel("Epsilon")
    plt.title("Epsilon - Dataset 300 items")

    set_y_scale(epsilon_300)

    plt.grid(True)
    plt.tight_layout()
    plt.show()




def plot_results_big_dataset_version(results):
    """
    results : dictionnaire
        clé    = nombre d'itérations (int)
        valeur = liste de chaînes contenant les métriques Hypervolume/Epsilon
    """

    # Regex : capture le type de métrique, le chemin du dataset, et la valeur
    pattern = re.compile(
        r'^\[\*\]\s*(Hypervolume|Epsilon)\s*for\s*dataset\s+(.+):\s+'
        r'([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*$'
    )

    # Regex pour extraire un nom court de dataset depuis le chemin
    # ex: ...pareto_sets_dataset_250_2\final_pareto.txt_dat -> "250_2"
    dataset_name_pattern = re.compile(r'pareto_sets_dataset_([^\\]+)\\')

    iterations = sorted(results.keys())

    # data[dataset_name][metric] = liste de valeurs (alignée sur `iterations`)
    data = {}

    for iteration in iterations:
        lines = results[iteration]

        # valeurs trouvées pour cette itération : {(dataset, metric): value}
        current = {}

        for line in lines:
            match = pattern.match(line)
            if not match:
                continue

            metric, path, value_str = match.groups()
            value = float(value_str)

            name_match = dataset_name_pattern.search(path)
            dataset_name = name_match.group(1) if name_match else path

            current[(dataset_name, metric)] = value

        # on met à jour data en gardant l'alignement avec `iterations`
        # (None si la valeur est absente pour cette itération)
        all_keys = {k for k in current.keys()}
        for dataset_name, metric in all_keys:
            data.setdefault(dataset_name, {}).setdefault(metric, [])

        # s'assurer que toutes les séries existantes reçoivent une valeur
        # (même None) à cette itération, pour rester alignées
        for dataset_name, metrics in data.items():
            for metric, series in metrics.items():
                series.append(current.get((dataset_name, metric)))

    # --------------------------------------------------
    # Fonction pour régler automatiquement l'axe Y
    # --------------------------------------------------

    def set_y_scale(values):
        valid_values = [v for v in values if v is not None]

        if not valid_values:
            return

        min_value = min(valid_values)
        max_value = max(valid_values)

        if min_value == max_value:
            margin = abs(min_value) * 0.1
            if margin == 0:
                margin = 1
        else:
            margin = (max_value - min_value) * 0.1

        plt.ylim(min_value - margin, max_value + margin)

    # --------------------------------------------------
    # Un plot par (dataset, métrique)
    # --------------------------------------------------

    dataset_names = sorted(data.keys())

    for dataset_name in dataset_names:
        for metric in ("Hypervolume", "Epsilon"):
            series = data[dataset_name].get(metric)
            if series is None:
                continue

            plt.figure(figsize=(10, 6))
            plt.plot(iterations, series, marker="o")

            plt.xlabel("Nombre maximal d'évaluations")
            plt.ylabel(metric)
            plt.title(f"{metric} - Dataset {dataset_name}")

            set_y_scale(series)

            plt.grid(True)
            plt.tight_layout()
            plt.show()
def make_dictionnary_results(paths):
  

    results = {}
    iterations = [25, 50, 75, 100]
    for path,iter in zip(paths, iterations):
        l=get_last_n_lines(path, 4)
        results[iter] = l
    print(results)
       
    return results



def get_lines_with_metrics(path):

    pattern = re.compile(

    r'^\[\*\]\s+(?:Epsilon|Hypervolume)\s+for dataset\s+.+:\s+[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\s*$'
    )

    matching_lines = []
    with open(path, 'r', encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.rstrip('\n')
            if pattern.match(line):
                matching_lines.append(line)
   
    return matching_lines


def make_dictionnary_results_big_dataset_version(paths):
  

    results = {}
    iterations = [25, 50, 75, 100]
    for path,iter in zip(paths, iterations):
        l=get_lines_with_metrics(path)
        results[iter] = l
    
       
    return results

def make_dictionnary_results_by_algo(paths,algo_names):
    """
    results_by_algo : dictionnaire
        clé   = nom de l'algo (str)
        valeur = dictionnaire results de cet algo
                 clé   = nombre d'itérations (int)
                 valeur = liste de chaînes contenant les moyennes
    """
    
    results_by_algo = {}
    for path,algo_name in zip(paths, algo_names):
        l=get_last_n_lines(path, 4)
        results_by_algo[algo_name] = l
    return results_by_algo

def get_code_path(execution_directory):
    log_file=os.path.join(execution_directory,"mo_mkp_aco-aco.log")
    
    with open(log_file, "r", encoding="utf-8", errors="replace") as f:
     text = f.read()

    m = re.search(r"Best Code Path Overall:.*?file://(.+?\.txt)", text)

    if m:
        best_code_path = m.group(1)
        return best_code_path
        # C:\Reevo\outputs\mo_mkp_aco-aco\2026-09-07_11-03-56\problem_iter3_response1.txt
    else:
        best_code_path = None
        print("Chemin non trouvé dans le fichier.")




def write_seed_heuristic(work_dir, heuristic_file):
    """Écrit le seed heuristic (prompts/<problem>/seed_func.txt) dans gpt.c / gpt.py du problème.
    Utilisé par eval.py en mode "val for basic heuristic"."""
    problem_name = os.path.basename(os.path.normpath(work_dir))
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(work_dir)))
    seed_path = os.path.join(root_dir, "prompts", problem_name, "seed_func.txt")
    with open(seed_path, "r", encoding="utf-8") as f:
        seed_code = f.read().strip()
    if heuristic_file.endswith(".c") and '#include "HBACO.h"' not in seed_code:
        seed_code = '#include "HBACO.h"\n' + seed_code
    output_path = os.path.join(work_dir, heuristic_file)
    with open(output_path, "w", encoding="utf-8", errors="replace") as f:
        f.write(seed_code + "\n")
    print(f"[*] Seed heuristic from {seed_path} written into {output_path}")
