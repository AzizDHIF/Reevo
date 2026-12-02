#include "HBACO.h"
#include <stdlib.h>
double heuristic(int index_item, double **weights, double *capacity, int nb_voisinage, int *voisinage, double *profit) {
    double h = 0.0;
    double threshold = 0.01; // dynamic threshold to prune unpromising items
    double total_weight = 0.0;

    for (int j = 0; j < dimension; j++) {
        double weight_contrib = weights[j][voisinage[index_item]] / (capacity[j] > 0 ? capacity[j] : 1);
        // Normalize contribution and add if above threshold
        if (weight_contrib > threshold) {
            total_weight += weight_contrib;
        }
    }

    // Early exit if total_weight is negligible
    if (total_weight < threshold) {
        return 0.0; // item is unpromising
    }

    // Calculate normalized heuristic based on profit and total weight
    h = profit[voisinage[index_item]] / total_weight;

    // Sparsify the heuristic by ensuring a minimum profit contribution
    return h > threshold ? h : 0.0; // return 0.0 if not promising
}
