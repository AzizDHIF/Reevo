#include "HBACO.h"
double heuristic(int index_item, double **weights, double *capacity, int nb_voisinage, int *voisinage, double *profit) {
double h = 0;
double total_profit = 0;

for (int j = 0; j < dimension; j++) {
if (weights[j][voisinage[index_item]] <= capacity[j]) {
total_profit += profit[voisinage[index_item]];
h += weights[j][voisinage[index_item]] / capacity[j];
} else {
total_profit = 0; // Sparsify to zero if constraint is violated
h = 0;            // No promising elements
break;
}
}

if (h == 0) {
return 0; // indicating unpromising selection
}

return (total_profit / h) * (1 + 0.1 * (1 - (total_profit / (total_profit + 1)))); // Champion influence on profitability
}
