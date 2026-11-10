#include "HBACO.h"
double heuristic(int index_item, double **weights, double *capacity, int nb_voisinage, int *voisinage, double *profit) {
// O(dimension) only, no loops over NBITEMS, no sorting, no dynamic allocation, no recursion.

int dimension = sizeof(capacity) / sizeof(capacity[0]); // Assume dimension is known through capacity array length
double total_profit = profit[voisinage[index_item]];
double weight_contribution = 0.0;
int is_feasible = 1; // To check feasibility

for (int d = 0; d < dimension; d++) {
weight_contribution += weights[voisinage[index_item]][d]; // Get the weight of the item in each dimension
if (weight_contribution > capacity[d]) {
is_feasible = 0; // If any weight exceeds capacity, mark as infeasible
break;
}
}

// If the item is feasible, return the profit; otherwise return a negative value indicating infeasibility
return is_feasible ? total_profit : -1.0;
}
