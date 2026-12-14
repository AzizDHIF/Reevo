"""Calcule le front de Pareto EXACT des instances bi-objectif (MO-MKP) par epsilon-contrainte.

Méthode (bi-objectif, maximisation des deux profits) :
  1. max f1  s.c.  f2 >= eps                     -> valeur f1*
  2. max f2  s.c.  f2 >= eps, f1 >= f1*          -> point non dominé (f1*, f2*)
  3. eps = f2* + 1 (profits ramenés à des entiers), et on recommence jusqu'à infaisabilité.
Les profits du fichier ont 6 décimales : multipliés par 1e6 ils sont entiers, ce qui rend
le pas "+1" exact. Seule limite : la tolérance d'intégralité de HiGHS (1e-6, non réglable
via scipy) ; le front est donc exact à ~1e-6 près sur les valeurs d'objectif.

Le front est écrit dans <dossier ref>/final_pareto_file.txt_dat, au format attendu par
eval.py (objectifs négés = minimisation). L'ancien fichier est d'abord sauvegardé dans
final_pareto_file.txt_dat.bak (une seule fois, l'original n'est jamais écrasé ensuite).
Si un calcul n'est pas prouvé complet (limite de temps), le résultat est fusionné avec
l'ancien front, puis filtré, pour ne jamais produire une référence moins bonne.

Usage :
  python build_exact_reference_fronts.py                  # train + val (100/300 items ; 500 désactivé)
  python build_exact_reference_fronts.py --sets train
  python build_exact_reference_fronts.py --sets val --items 100 300 --time-limit 3600
"""
import argparse
import json
import os
import shutil
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

WORK_DIR = os.path.dirname(os.path.abspath(__file__))
SCALE = 10**6  # les profits des instances ont 6 décimales
REF_NAME = "final_pareto_file.txt_dat"


def read_instance(path):
    with open(path, "r", encoding="utf-8") as f:
        lines = [l.strip() for l in f if l.strip()]
    n_obj, n_items = map(int, lines[0].split())
    capacities = np.zeros(n_obj)
    weights = np.zeros((n_obj, n_items))
    profits = np.zeros((n_obj, n_items))
    idx = 1
    for k in range(n_obj):
        capacities[k] = float(lines[idx]); idx += 1
        for j in range(n_items):
            idx += 1  # ligne "item_j"
            weights[k, j] = float(lines[idx]); idx += 1
            profits[k, j] = float(lines[idx]); idx += 1
    return capacities, weights, profits


def nondominated_max(points):
    """Filtre les points non dominés (maximisation, 2 objectifs), doublons retirés."""
    pts = sorted(set(points), key=lambda p: (-p[0], -p[1]))
    front, best_f2 = [], -np.inf
    for f1, f2 in pts:
        if f2 > best_f2:
            front.append((f1, f2))
            best_f2 = f2
    return front


def exact_front(instance_path, time_limit):
    capacities, weights, profits = read_instance(instance_path)
    n_obj, n_items = weights.shape
    if n_obj != 2:
        raise ValueError(f"{instance_path}: {n_obj} objectifs, ce script ne traite que le bi-objectif")
    p_int = np.rint(profits * SCALE).astype(np.int64)
    if np.abs(profits * SCALE - p_int).max() > 1e-3:
        raise ValueError(f"{instance_path}: profits avec plus de 6 décimales, le pas entier ne serait pas exact")
    p_orig = p_int / SCALE
    capacity_constraint = LinearConstraint(weights, -np.inf, capacities)
    integrality, bounds = np.ones(n_items), Bounds(0, 1)

    start = time.monotonic()
    complete = True

    def solve(obj, lb_f2, lb_f1=None):
        nonlocal complete
        remaining = time_limit - (time.monotonic() - start)
        if remaining <= 0:
            complete = False
            return None
        constraints = [capacity_constraint]
        # Contraintes en unités d'origine (mieux conditionnées que les entiers ~1e8).
        # Borne à -0.5 unité entière : équivalent exact pour des profits entiers.
        if lb_f2 is not None:
            constraints.append(LinearConstraint(p_orig[1][None, :], (lb_f2 - 0.5) / SCALE, np.inf))
        if lb_f1 is not None:
            constraints.append(LinearConstraint(p_orig[0][None, :], (lb_f1 - 0.5) / SCALE, np.inf))
        res = milp(-p_orig[obj], constraints=constraints, integrality=integrality, bounds=bounds,
                   options={"mip_rel_gap": 0, "time_limit": remaining})
        if res.status == 2:          # infaisable : le front est terminé
            return None
        if res.status != 0:          # limite de temps ou autre : résultat non prouvé optimal
            complete = False
            if res.x is None:
                return None
        return np.rint(res.x)

    points, eps, n_rejected = [], None, 0
    while True:
        x = solve(0, eps)
        if x is None:
            break
        f1 = int(p_int[0] @ x)
        x2 = solve(1, eps, f1)
        if x2 is not None:
            x = x2
        # HiGHS (via scipy) a une tolérance d'intégralité de 1e-6 non réglable : les objectifs
        # sont donc recalculés exactement, en entiers, sur la solution arrondie. Un point dont
        # la solution arrondie respecte les capacités est une vraie solution : il est conservé
        # (le filtre final retire les éventuels points dominés).
        f1, f2 = int(p_int[0] @ x), int(p_int[1] @ x)
        if np.all(weights @ x <= capacities + 1e-9):
            points.append((f1, f2))
        else:
            n_rejected += 1
        new_eps = f2 + 1
        eps = new_eps if eps is None else max(eps + 1, new_eps)  # progression garantie
        if not complete:
            break
    if n_rejected:
        print(f"{instance_path}: {n_rejected} solution(s) arrondie(s) hors capacité ignorée(s)", flush=True)
    return [(f1 / SCALE, f2 / SCALE) for f1, f2 in nondominated_max(points)], complete, time.monotonic() - start


def read_front_min(path):
    """Lit un front écrit en minimisation (objectifs négés) et le renvoie en maximisation."""
    pts = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            parts = line.split()
            if len(parts) == 2:
                pts.append((-float(parts[0]), -float(parts[1])))
    return pts


def process(instance_path, ref_dir, time_limit):
    front, complete, elapsed = exact_front(instance_path, time_limit)
    ref_file = os.path.join(ref_dir, REF_NAME)
    backup = ref_file + ".bak"
    old = []
    if os.path.exists(ref_file):
        if not os.path.exists(backup):
            shutil.copyfile(ref_file, backup)
        old = read_front_min(backup)
    merged = front if complete else nondominated_max(front + old)
    os.makedirs(ref_dir, exist_ok=True)
    with open(ref_file, "w", encoding="utf-8") as f:
        for f1, f2 in sorted(merged, key=lambda p: -p[0]):
            f.write(f"{-f1:.6f}\t{-f2:.6f}\n")
    info = {"instance": os.path.relpath(instance_path, WORK_DIR), "exact": complete,
            "n_points": len(merged), "n_points_old": len(old), "seconds": round(elapsed, 1),
            "method": "epsilon-constraint MILP (HiGHS via scipy.optimize.milp)"
                      + ("" if complete else ", time limit hit: merged with previous reference")}
    with open(os.path.join(ref_dir, "reference_info.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2)
    return info


def tasks(sets, items):
    out = []
    if "train" in sets:
        for i in range(5):
            out.append((f"dataset/mood_train_dataset/dataset_{i}_instance_100_items_2_objectifs.txt",
                        f"dataset/mood_train_dataset/ref_dataset_{i}"))
    if "val" in sets:
        for n in items:
            for i in range(5):
                out.append((f"dataset/mood_val_dataset/dataset_{i}_instance_{n}_items_2_objectifs.txt",
                            f"dataset/mood_val_dataset/ref_dataset_{i}_{n}_items"))
    return [(os.path.join(WORK_DIR, a), os.path.join(WORK_DIR, b)) for a, b in out]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sets", nargs="+", default=["train", "val"], choices=["train", "val"])
    parser.add_argument("--items", nargs="+", type=int, default=[100, 300])
    # parser.add_argument("--items", nargs="+", type=int, default=[100, 300, 500])  # 500 items désactivé
    parser.add_argument("--time-limit", type=float, default=7200, help="secondes max par instance")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    args = parser.parse_args()

    jobs = tasks(args.sets, args.items)
    print(f"{len(jobs)} instances, {args.workers} processus, limite {args.time_limit:.0f} s par instance", flush=True)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(process, inst, ref, args.time_limit): inst for inst, ref in jobs}
        for fut in as_completed(futures):
            info = fut.result()
            status = "EXACT" if info["exact"] else "PARTIEL (fusionné avec l'ancien)"
            print(f"[{status}] {info['instance']}: {info['n_points']} points "
                  f"(ancien : {info['n_points_old']}) en {info['seconds']} s", flush=True)
