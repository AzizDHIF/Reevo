import subprocess
import pandas as pd
from pathlib import Path
import subprocess
import sys
import os
import logging
from pathlib import Path
import shutil
import time 
RUN_DIR = Path(os.getcwd())  # dossier créé par Hydra pour cette exécution
WORK_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, r"C:\Reevo")
from utils.utils import *
import re

import sys
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

nb_seeds=3
HERE = Path(__file__).resolve().parent   # C:\Reevo\problems\mo_tsp


train_dataset_config={
            "dataset_0_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 1},
            "dataset_1_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 2},
            "dataset_2_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 3}}
        
val_dataset_config={
                "dataset_0_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 6},
                "dataset_1_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 7},
                "dataset_2_24_cities": {"n_cities": 24, "n_objectives": 2, "seed": 8},
                "dataset_0_32_cities": {"n_cities": 32, "n_objectives": 2, "seed": 11},
                "dataset_1_32_cities": {"n_cities": 32, "n_objectives": 2, "seed": 12},
                "dataset_2_32_cities": {"n_cities": 32, "n_objectives": 2, "seed": 13}}
               


if __name__ == "__main__":

    print("[*] Running ...")
    mood = sys.argv[2]
    # mood est ensuite remplacé par "val" / "train"
    basic_heuristic = mood in ["val for basic heuristic", "train for basic heuristic"]
    if basic_heuristic:
        # écrire le seed heuristic dans gpt.py puis lancer l'évaluation en mode val / train
        write_seed_heuristic(WORK_DIR, "gpt.py")
        mood = "val" if mood == "val for basic heuristic" else "train"

    dataset_config= train_dataset_config if mood == "train" else val_dataset_config
    
    
    print(f"[*] Mood: {mood}")
    assert mood in ["train", "val","final_val"]

  

    if mood == 'train':
        
        try:
            RESPONSE_ID = sys.argv[1]    
            RUN_WORK = Path(WORK_DIR) / f"run_{RESPONSE_ID}" 
            delete_worker_repo(RESPONSE_ID)  
            robust_remove(RUN_WORK)               # "-1" en mode val, ce qui donne le worker w-1
            REPO_DIR = prepare_worker_repo(RESPONSE_ID)    # copie une seule fois, puis réutilisée
            heuristic_path = REPO_DIR / "search_spaces" / "bias.py"
            
            id_response_folder = f"results_individual_{RESPONSE_ID}"
            start_time_train=time.perf_counter()
            
            vider_dossier(os.path.join(WORK_DIR,id_response_folder))
            
            #result files 
            pareto_set_dirs=[os.path.join(WORK_DIR,f"{id_response_folder}\\pareto_set\\pareto_sets_dataset_{i}") for i in range(3)]
            train_results=[(os.path.join(i,f"final_pareto.txt_dat")) for i in pareto_set_dirs]
            pareto_ref_files=[os.path.join(WORK_DIR,rf"dataset\mood_train_dataset\ref_dataset_{i}_24_cities\final_pareto_file.txt_dat") for i in [0,1,2]]
            os.makedirs(os.path.join(WORK_DIR,id_response_folder), exist_ok=True)
            for pareto_dir in pareto_set_dirs:
                os.makedirs(pareto_dir, exist_ok=True)
            
            #écriture de l'heuristique

            shutil.copyfile(os.path.join(WORK_DIR, "gpt.py"), heuristic_path)
           
            #lancer pareto_nrpa sur les datasets du train
            print("[*] Running Pareto-NRPA on training datasets...")
            for seed in range(1, nb_seeds + 1):
                for dataset_info,pareto_dir in zip(dataset_config.values(),pareto_set_dirs):
                    run_pareto_nrpa(RUN_WORK, REPO_DIR, pareto_dir, dataset_info, seed)
           
                
            
            print("[*] Concatenating Pareto sets and filtering with nondominated.exe...")
            #concaténer les sets de pareto extraits pour chaque dataset

            for pareto_dir in pareto_set_dirs:
                concatenate_pareto_sets(WORK_DIR,pareto_dir,nb_seeds)
                      
            print("[*] Calculating  hypervolume and epsilon...")
            #calcul des deux métriques epsilon et hypervolume
            
            ##hypervolume
            # train : HV brut (non normalisé) uniquement ; c'est aussi la valeur optimisée par ReEvo
            # (train de l'heuristique de base : HV brut et HV normalisé)
            mean_hypervolume,mean_normalized_hypervolume=calculate_meanHypervolumes(WORK_DIR,train_results,pareto_ref_files,with_normalized=basic_heuristic)
            ##epsilon
            mean_epsilon=calculate_meanEpsilon(WORK_DIR,train_results,pareto_ref_files)
            metric=sys.argv[3] if len(sys.argv) > 3 else "hypervolume"
            assert metric in ["hypervolume","epsilon"]
            elapsed_train = time.perf_counter() - start_time_train
            print(f"execution time for evaluation : {elapsed_train:.2f} seconds ({elapsed_train/60:.2f} minutes)")
                         
            if basic_heuristic:
                # résultats du train de l'heuristique de base, à côté de ses fronts de Pareto
                shutil.copytree(
                    os.path.join(WORK_DIR, id_response_folder, "pareto_set"),
                    os.path.join(WORK_DIR, "basic_heuristic_evaluation", "pareto_set_train"),
                    dirs_exist_ok=True,
                )
                metric_lines = [
                    f"execution time for evaluation : {elapsed_train:.2f} seconds ({elapsed_train/60:.2f} minutes)",
                    "[*] Average for hypervolume and epsilon on train datasets:",
                    f"[*] Average for hypervolume for train dataset 24 cities: {mean_normalized_hypervolume}",
                    f"[*] Average for non-normalized hypervolume for train dataset 24 cities: {mean_hypervolume}",
                    f"[*] Average for epsilon for train dataset 24 cities: {mean_epsilon}",
                ]
                for line in metric_lines:
                    print(line)
                metrics_file = os.path.join(WORK_DIR, "basic_heuristic_evaluation", "metrics_of_basic_heuristics_train.txt")
                with open(metrics_file, "w", encoding="utf-8") as f:
                    f.write("\n".join(metric_lines) + "\n")
                print(f"[*] Metrics written to {metrics_file}")
                print(f"[*] OBJ: {mean_hypervolume if metric=='hypervolume' else mean_epsilon}")

            elif metric=="hypervolume":
                print("[*] moyenne pour hypervolume (non normalisé) :")
                
                print(f"[*] OBJ: {mean_hypervolume}")
            else:
                print("[*] moyenne pour epsilon :")
                        
                print(f"[*] OBJ: {mean_epsilon}")

          

        finally:
            #Supprimer les dossiers de sets de pareto temporaire
            robust_remove(os.path.join(WORK_DIR,"runs"))
            robust_remove(os.path.join(WORK_DIR,"outputs"))
            robust_remove(RUN_WORK)
            robust_remove(os.path.join(WORK_DIR, id_response_folder))
            delete_worker_repo(RESPONSE_ID)

           

            
    elif mood == 'val':
        try:
            
            # À supprimer
            heuristic_path=r"C:\pareto-nrpa\search_spaces\bias.py"
            start_time_eval = time.perf_counter() 
            logging.info(f"[*] Evaluating ...")
            os.makedirs(os.path.join(WORK_DIR,"pareto_set_val"), exist_ok=True)
            from itertools import product
      
            val_pareto_ref_files_24_cities=[os.path.join(WORK_DIR,f"dataset\\mood_val_dataset\\ref_dataset_{i}_24_cities\\final_pareto_file.txt_dat") for i in range(3)]
            val_pareto_ref_files_32_cities=[os.path.join(WORK_DIR,f"dataset\\mood_val_dataset\\ref_dataset_{i}_32_cities\\final_pareto_file.txt_dat") for i in range(3)]
            pareto_set_dirs=[os.path.join(os.path.join(WORK_DIR,"pareto_set_val"),f"pareto_sets_dataset_{i}_{j}_cities") for j in [24,32] for i in range(3) ]
            val_results=[(os.path.join(i,f"final_pareto.txt_dat")) for i in pareto_set_dirs ]
            
            val_results_24_cities = [os.path.join(d, "final_pareto.txt_dat") for d in pareto_set_dirs[:3]]
            val_results_32_cities = [os.path.join(d, "final_pareto.txt_dat") for d in pareto_set_dirs[3:]]
            for pareto_dir in pareto_set_dirs:
                            os.makedirs(pareto_dir, exist_ok=True)
            #écriture de l'heuristique
            shutil.copyfile(os.path.join(WORK_DIR, "gpt.py"), heuristic_path)
            
            
            print("[*] Running Pareto_NRPA on EVAL datasets...")
         
            for seed in range(1,nb_seeds+1):
                for dataset_info,pareto_dir in zip(dataset_config.values(),pareto_set_dirs):
                        classical_run_pareto_nrpa(HERE,pareto_dir,dataset_info,seed)


            print("[*] Concatenating Pareto sets and filtering with nondominated.exe...")
            #concaténer les sets de pareto extraits pour chaque dataset

            for pareto_dir in pareto_set_dirs:
                concatenate_pareto_sets(WORK_DIR,pareto_dir,nb_seeds)
            
            print("[*] Calculating  hypervolume and epsilon...")
            #calcul des deux métriques epsilon et hypervolume
            
            
            ##hypervolume
            
            # val : HV brut ET HV normalisé
            mean_raw_hypervolume_24cities,mean_hypervolume_24cities =calculate_meanHypervolumes(WORK_DIR,val_results_24_cities,val_pareto_ref_files_24_cities)
            mean_raw_hypervolume_32cities,mean_hypervolume_32cities =calculate_meanHypervolumes(WORK_DIR,val_results_32_cities,val_pareto_ref_files_32_cities)

            ##epsilon
            mean_epsilon_24cities =calculate_meanEpsilon(WORK_DIR,val_results_24_cities,val_pareto_ref_files_24_cities)
            mean_epsilon_32cities =calculate_meanEpsilon(WORK_DIR,val_results_32_cities,val_pareto_ref_files_32_cities)
            
            if basic_heuristic:
                shutil.copytree(
                    os.path.join(WORK_DIR, "pareto_set_val"),
                    os.path.join(WORK_DIR, "basic_heuristic_evaluation", "pareto_set_val"),
                    dirs_exist_ok=True,
                )
            else:
                copy_folder_to_run_dir(
                    source_dir=os.path.join(WORK_DIR, "pareto_set_val"),
                    dest_dir=RUN_DIR
                )

            elapsed_eval = time.perf_counter() - start_time_eval

            metric_lines = [
                f"execution time for evaluation : {elapsed_eval:.2f} seconds ({elapsed_eval/60:.2f} minutes)",
                "[*] Average for hypervolume and epsilon:",
                f"[*] Average for hypervolume for dataset 24 cities: {mean_hypervolume_24cities}",
                f"[*] Average for non-normalized hypervolume for dataset 24 cities: {mean_raw_hypervolume_24cities}",
                f"[*] Average for epsilon for dataset 24 cities: {mean_epsilon_24cities}",
                f"[*] Average for hypervolume for dataset 32 cities: {mean_hypervolume_32cities}",
                f"[*] Average for non-normalized hypervolume for dataset 32 cities: {mean_raw_hypervolume_32cities}",
                f"[*] Average for epsilon for dataset 32 cities: {mean_epsilon_32cities}",
            ]
            for line in metric_lines:
                print(line)

            if basic_heuristic:
                # résultats de la validation de l'heuristique de base
                metrics_file = os.path.join(WORK_DIR, "basic_heuristic_evaluation", "metrics_of_basic_heuristics.txt")
                with open(metrics_file, "w", encoding="utf-8") as f:
                    f.write("\n".join(metric_lines) + "\n")
                print(f"[*] Metrics written to {metrics_file}")

            
            
        finally:
            
            robust_remove(os.path.join(WORK_DIR, "pareto_set_val"))
            robust_remove(os.path.join(WORK_DIR,"runs"))
            robust_remove(os.path.join(WORK_DIR,"outputs"))
            
            for i in range(20): # we assume the maximum population size is 20
               
                robust_remove(os.path.join(WORK_DIR,f"results_individual_{i}"))

