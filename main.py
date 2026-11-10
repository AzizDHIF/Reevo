from unittest import result

import hydra
import logging 
import os
from pathlib import Path
import subprocess
from utils import utils
from utils.utils import sweep, extract_code_from_generator, make_dictionnary_results_big_dataset_version,get_code_path, init_client, plot_results_big_dataset_version, plot_results_different_algos, print_hyperlink, plot_results, make_dictionnary_results,make_dictionnary_results_by_algo
import sys
import yaml 
import time
ROOT_DIR = os.getcwd()
logging.basicConfig(level=logging.INFO)
env = os.environ.copy()
env["PYTHONUTF8"] = "1"
env["PYTHONIOENCODING"] = "utf-8:replace"

@hydra.main(version_base=None, config_path="cfg", config_name="config")
def main(cfg):
    utils.init_config(cfg) 
    start_time = time.perf_counter()  # <-- début du chrono
    workspace_dir = Path.cwd()
    ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
    sweep(f"{ROOT_DIR}/problems/{cfg.problem.problem_name}")
    #Initialisation de la clé api si le llm_client est groq
    api_key_path=os.path.join(ROOT_DIR, "api_key.yaml")
    os.environ["GROQ_API_KEY"] = yaml.safe_load(open(api_key_path, "r"))[f"api_0"]
    
    
    logging.info(f"Current working directory: {os.getcwd()}")
    # Set logging level
    logging.info(f"Workspace: {print_hyperlink(workspace_dir)}")
    logging.info(f"Project Root: {print_hyperlink(ROOT_DIR)}")
    logging.info(f"Using LLM: {cfg.get('model', cfg.llm_client.model)}")
    logging.info(f"Using Algorithm: {cfg.algorithm}")

    client = init_client(cfg)
    # optional clients for operators (ReEvo)
    long_ref_llm = hydra.utils.instantiate(cfg.llm_long_ref) if cfg.get("llm_long_ref") else None
    short_ref_llm = hydra.utils.instantiate(cfg.llm_short_ref) if cfg.get("llm_short_ref") else None
    crossover_llm = hydra.utils.instantiate(cfg.llm_crossover) if cfg.get("llm_crossover") else None
    mutation_llm = hydra.utils.instantiate(cfg.llm_mutation) if cfg.get("llm_mutation") else None
    
    if cfg.algorithm == "reevo":
        from reevo import ReEvo as LHH
    elif cfg.algorithm == "ael":
        from baselines.ael.ga import AEL as LHH
    elif cfg.algorithm == "eoh":
        from baselines.eoh import EoH as LHH
    else:
        raise NotImplementedError

    # Main algorithm
    if cfg.algorithm != "reevo":
        lhh = LHH(cfg, ROOT_DIR, client)
    else:
        lhh = LHH(cfg, ROOT_DIR, client, long_reflector_llm=long_ref_llm, short_reflector_llm=short_ref_llm, 
                  crossover_llm=crossover_llm, mutation_llm=mutation_llm)
        
    best_code_overall, best_code_path_overall = lhh.evolve()
    logging.info(f"Best Code Overall: {best_code_overall}")
    best_path = best_code_path_overall.replace(".c", ".txt").replace("code", "response")
    logging.info(f"Best Code Path Overall: {print_hyperlink(best_path, best_code_path_overall)}")
    
    # Run validation and redirect stdout to a file "best_code_overall_stdout.txt"
    output_file = f"{ROOT_DIR}/problems/{cfg.problem.problem_name}/gpt.c" if cfg.problem.coding_language == "c" else f"{ROOT_DIR}/problems/{cfg.problem.problem_name}/gpt.py"
    with open(output_file, 'w', encoding="utf-8", errors="replace") as file:
        file.writelines(extract_code_from_generator(cfg.problem.coding_language, best_code_overall) + '\n')
    test_script = f"{ROOT_DIR}/problems/{cfg.problem.problem_name}/eval.py"
    test_script_stdout = "best_code_overall_val_stdout.txt"
    logging.info(f"Running validation script...: {print_hyperlink(test_script)}")
    start_time_eval = time.perf_counter() 

    with open(test_script_stdout, 'w', encoding="utf-8", errors="replace") as stdout:
        subprocess.run([sys.executable, test_script, "-1", "val"], stdout=stdout, env=env)
    elapsed_eval = time.perf_counter() - start_time_eval  # <-- fin du chrono
    logging.info(f"execution time for evaluation : {elapsed_eval:.2f} seconds ({elapsed_eval/60:.2f} minutes)")
    logging.info(f"Validation script finished. Results are saved in {print_hyperlink(test_script_stdout)}.")
    
    # Print the results
    with open(test_script_stdout, 'r', encoding="utf-8", errors="replace") as file:
        for line in file.readlines():
            logging.info(line.strip())
    
    elapsed = time.perf_counter() - start_time  # <-- fin du chrono
    logging.info(f"Total execution time: {elapsed:.2f} seconds ({elapsed/60:.2f} minutes)")

    sweep(f"{ROOT_DIR}/problems/{cfg.problem.problem_name}")

    
if __name__ == "__main__":

    if sys.argv[1]=="plot_results":
        
        plot_results(make_dictionnary_results([r"outputs\mo_mkp_aco-aco\2026-09-08_21-39-00\best_code_overall_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-08_22-53-50\best_code_overall_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-09_00-07-23\best_code_overall_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-09_01-34-37\best_code_overall_val_stdout.txt"]))
        



    if sys.argv[1]=="plot_results_different_algos":
        algo_names=["experts_designed_heuristic", "best_heuristic_for_config C ", "best_heuristic_for_config D "]
        plot_results_different_algos(make_dictionnary_results_by_algo([r"problems\mo_mkp_aco\basic_heuristic_evaluation\metric_of_basic_heuristic.txt",r"outputs\mo_mkp_aco-aco\2026-09-09_01-34-37\best_code_overall_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-08_17-55-03\best_code_overall_val_stdout.txt"], algo_names))




    if sys.argv[1]=="plot_results_big_dataset_version":

        plot_results_big_dataset_version(make_dictionnary_results_big_dataset_version([r"outputs\mo_mkp_aco-aco\2026-09-07_11-03-56\best_code_overall_final_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-07_11-45-13\best_code_overall_final_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-07_12-37-37\best_code_overall_final_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-07_14-17-29\best_code_overall_final_val_stdout.txt"]))

        plot_results_big_dataset_version(make_dictionnary_results_big_dataset_version([r"outputs\mo_mkp_aco-aco\2026-09-07_19-40-33\best_code_overall_final_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-07_20-01-30\best_code_overall_final_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-07_21-18-50\best_code_overall_final_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-08_01-41-58\best_code_overall_final_val_stdout.txt"]))

        plot_results_big_dataset_version(make_dictionnary_results_big_dataset_version([r"outputs\mo_mkp_aco-aco\2026-09-08_10-38-37\best_code_overall_final_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-08_11-27-11\best_code_overall_final_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-08_12-21-03\best_code_overall_final_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-08_17-55-03\best_code_overall_final_val_stdout.txt"]))

        plot_results_big_dataset_version(make_dictionnary_results_big_dataset_version([r"outputs\mo_mkp_aco-aco\2026-09-08_21-39-00\best_code_overall_final_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-08_22-53-50\best_code_overall_final_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-09_00-07-23\best_code_overall_final_val_stdout.txt",r"outputs\mo_mkp_aco-aco\2026-09-09_01-34-37\best_code_overall_final_val_stdout.txt"]))

        




    if sys.argv[1]=="final_eval":

            execution_directories=[r"outputs\mo_mkp_aco-aco\2026-09-08_11-27-11"]
            code_paths=[get_code_path(i) for i in execution_directories]
            
            workspace_dir = Path.cwd()
            ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
            test_script = f"{ROOT_DIR}/problems/mo_mkp_aco/eval.py"
            for directory_path,best_code_path in zip(execution_directories,code_paths):
                test_script_stdout=os.path.join(directory_path,"best_code_overall_final_val_stdout.txt")
                logging.info(f"Running final validation script...: {print_hyperlink(test_script)}")
                start_time_eval = time.perf_counter() 
            
                with open(test_script_stdout, 'w', encoding="utf-8", errors="replace") as stdout:
                    result=subprocess.run([sys.executable, test_script, "-1", "final_val",best_code_path,directory_path ], stdout=stdout,stderr=subprocess.PIPE,text=True,check=False, env=env,encoding="utf-8",errors="replace")
                elapsed_eval = time.perf_counter() - start_time_eval  # <-- fin du chrono
                logging.info(f"execution time for evaluation of {directory_path} : {elapsed_eval:.2f} seconds ({elapsed_eval/60:.2f} minutes)")

                if result.returncode != 0:
                    logging.error(
                        f"Le script de validation a échoué (code retour {result.returncode}).\n"
                        f"STDERR:\n{result.stderr}\n"
                        f"Voir aussi la sortie standard : {print_hyperlink(test_script_stdout)}"
                    )
                    # Optionnel : relancer l'exception pour stopper l'exécution
                    raise RuntimeError(
                        f"Validation script failed with code {result.returncode}. STDERR:\n{result.stderr}"
                    )
                else:
                 logging.info(f"Validation script finished. Results are saved in {print_hyperlink(test_script_stdout)}.")

                
                # Print the results
                with open(test_script_stdout, 'r', encoding="utf-8", errors="replace") as file:
                    for line in file.readlines():
                        logging.info(line.strip())
                    
            

    else:
        
        main()
        
    