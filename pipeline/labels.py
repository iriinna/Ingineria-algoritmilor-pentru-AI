"""The fixed label scheme (plan section 2.3). The guide explains it and cannot change it."""

from __future__ import annotations

TOPICS: dict[str, dict[str, str]] = {
    "math": {
        "numbers_sets_logic": "numbers, radicals, modulus, integer part, sets, logic, induction",
        "functions_basic": "domain, graph, injective/surjective, composition, quadratic and linear functions",
        "equations_inequalities": "equations, inequalities and systems (polynomial, rational, irrational, exponential, logarithmic), parameters",
        "sequences_progressions": "arithmetic and geometric progressions, recurrences without limits",
        "combinatorics_probability": "permutations, arrangements, combinations, binomial theorem, probability",
        "complex_numbers": "complex numbers",
        "polynomials": "divisibility, roots, Viète, polynomial remainder",
        "matrices_determinants_systems": "matrices, determinants, rank, linear systems",
        "algebraic_structures": "composition laws, groups, rings, fields",
        "limits_continuity": "limits of sequences and functions, continuity, asymptotes",
        "derivatives": "derivatives, monotonicity, extrema, convexity, function study, inequalities proved with derivatives",
        "integrals": "antiderivatives, definite integrals, areas, volumes, limits of integrals",
        "trigonometry": "trigonometry",
        "geometry_analytic": "vectors, coordinates, lines and conics in the plane",
        "geometry_synthetic": "plane and solid geometry without coordinates",
        "math_other": "anything that fits none of the above (must stay < 5%)",
    },
    "informatics": {
        "cs_basics": "expressions, conditions, loops, digit manipulation, pseudocode tracing",
        "cs_number_algorithms": "divisors, primes, gcd, number bases",
        "cs_arrays_sorting": "1-D arrays, searching, sorting",
        "cs_matrices": "2-D arrays",
        "cs_strings": "strings",
        "cs_recursion": "recursion, divide and conquer",
        "cs_backtracking": "backtracking, generating combinatorial objects",
        "cs_dynamic_programming": "dynamic programming",
        "cs_graphs_trees": "graphs and trees (theory and algorithms)",
        "cs_data_structures": "stacks, queues, linked lists, structs, files",
        "cs_other": "anything that fits none of the above (must stay < 5%)",
    },
}
ITEM_TYPES = ["program", "multiple_choice", "proof", "problem"]
DIFFICULTIES = [1, 2, 3]
