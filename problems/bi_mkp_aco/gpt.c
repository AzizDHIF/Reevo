#include "HBACO.h"
double heuristic(int index_item, double **weights, double *capacity, int nb_voisinage, int *voisinage, double *profit) {
    double h = 0.0;
    double total_profit = 0.0;
    double rarity_factor = 1.0; // A factor to denote item scarcity
    int feasible = 1;

    // Incorporate rarity into the profit for more differentiation
    double item_profit = profit[voisinage[index_item]] * rarity_factor;

    for (int j = 0; j < dimension; j++) {
        if (weights[j][voisinage[index_item]] <= capacity[j]) {
            h += weights[j][voisinage[index_item]] / capacity[j];
            total_profit += item_profit;
        } else {
            feasible = 0; // Item violates capacity constraint
            break;
        }
    }

    // Apply heuristic and normalize profit; introduce a small penalty if exceeding capacity
    double penalty_factor = feasible ? (1.0 - (h / dimension)) : 0.5; // Dynamic penalty based on contribution
    return feasible ? (total_profit / (h + 1e-5)) * penalty_factor : 0; // +1e-5 to avoid division by zero
}
