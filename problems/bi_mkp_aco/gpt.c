#include "HBACO.h"
double heuristic(int index_item, double **weights, double *capacity, int nb_voisinage, int *voisinage, double *profit)
{
double h = 0.0;
const double epsilon = 1e-10; // Small value to prevent division issues
double promisingSum = 0.0;

// Check weight capacity early
for (int j = 0; j < dimension; j++) {
if (weights[j][voisinage[index_item]] > capacity[j]) {
return 0.0; // Disqualified if limits are exceeded
}
h += weights[j][voisinage[index_item]] / (capacity[j] + epsilon);
}

// If h is zero (no viable solutions), return zero
if (h == 0.0) return 0.0;

// More nuanced assessment of contribution
promisingSum = profit[voisinage[index_item]] / h;

// Return promising contributions, ensuring meaningful thresholds
return (promisingSum > 1.0 ? promisingSum : 0.0);
}
