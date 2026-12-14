# Label guide v1

Every exercise gets one **topic**, one **item type** and one **difficulty**. Read the whole exercise, with its answer options, and solve it at least in outline before choosing. Examples are quoted from the corpus as extracted, so some formulas are flattened.

## Topic

Choose exactly one topic, from the list of the exercise's subject.

**Tie rule:** the topic of the technique needed in the decisive step. If still tied, the topic listed first in the table.

### math

| Topic | Covers | Example |
|---|---|---|
| `numbers_sets_logic` | numbers, radicals, modulus, integer part, sets, logic, induction | Consideram in R ecuatia x + 2 3 = x + 1 4 , unde [a] reprezinta partea intreaga a … (ubb-math-2022-055) |
| `functions_basic` | domain, graph, injective/surjective, composition, quadratic and linear functions | Functia f : R →R , f(x) = x2 + 2mx −1 ; x ≤0 mx −1 ; x > 0 , m ∈R∗, este injectiva daca: … (utcn-math-2025-103) |
| `equations_inequalities` | equations, inequalities and systems (polynomial, rational, irrational, exponential, logarithmic), parameters | Consideram in R ecuatia log3 √ 3 + x + log9(3 −x) = 1 2. Multimea solutiilor ecuatiei … (ubb-math-2026-883) |
| `sequences_progressions` | arithmetic and geometric progressions, recurrences without limits | Suma primilor 8 termeni ai unei progresii aritmetice este egala cu 64, in timp ce suma … (ubb-math-2026-816) |
| `combinatorics_probability` | permutations, arrangements, combinations, binomial theorem, probability | Probabilitatea ca, alegand un numar din multimea numerelor naturale de trei cifre, acesta … (uaic-math-2025-004) |
| `complex_numbers` | complex numbers | Daca z este un numar complex pentru care z2 = √ 7 + 3i, atunci modulul lui z este: A −2 B … (unibuc-math-2017-057) |
| `polynomials` | divisibility, roots, Viète, polynomial remainder | Restul impartirii polinomului X100 −X50 + 1 la polinomul X2 + X + 1 este: A 2X + 2 B −X + … (unibuc-math-2019-039) |
| `matrices_determinants_systems` | matrices, determinants, rank, linear systems | Daca A = 1 2 2 3 ∈M2(R), atunci determinantul matricei A2017 este: A 1 B 2017 C −1 D 0 (unibuc-math-2017-027) |
| `algebraic_structures` | composition laws, groups, rings, fields | Pe multimea R a numerelor reale definim legea de compozitie x∗y = xy−2x−2y+6. Stiind ca … (ubb-math-2026-835) |
| `limits_continuity` | limits of sequences and functions, continuity, asymptotes | Numarul asimptotelor functiei f : R∗→R, f(x) = x − p \|x2 + x\| x este: A 4 B 1 C 3 D 2 (unibuc-math-2015-051) |
| `derivatives` | derivatives, monotonicity, extrema, convexity, function study, inequalities proved with derivatives | Se da functia f : R →R, f(x) = ex(x2 + 6x + m), unde m este un parametru real. Functia f … (utcn-math-2025-404) |
| `integrals` | antiderivatives, definite integrals, areas, volumes, limits of integrals | Z π 0 x · cos x dx este: A −2 B π −2 C 2 −π D π + 2 E 0 (utcn-math-2025-907) |
| `trigonometry` | trigonometry | Care dintre urmatoarele afirmatii sunt adevarate? A sin 11π 7 > 0; B sin 2π 9 > 0; C sin … (ubb-math-2026-602) |
| `geometry_analytic` | vectors, coordinates, lines and conics in the plane | In reperul cartezian xOy se dau punctele A(4, 2), B(−2, 6) si C(8, −2), si G centrul de … (ubb-math-2026-1177) |
| `geometry_synthetic` | plane and solid geometry without coordinates | Cercul inscris intr-un triunghi echilateral are raza de 2. Aria triunghiului este egala … (unibuc-math-2015-056) |
| `math_other` | anything that fits none of the above (must stay < 5%) | (5p) La un examen de admitere la facultate 60% din totalul candidatilor sunt reprezentati … (ase-math-2025-084) |

### informatics

| Topic | Covers | Example |
|---|---|---|
| `cs_basics` | expressions, conditions, loops, digit manipulation, pseudocode tracing | Fie variabila k care memoreaza un numar natural. Care dintre expresiile de mai jos are … (ubb-programming-2026-011) |
| `cs_number_algorithms` | divisors, primes, gcd, number bases | Se considera expresia E = ABCD(16)+132(8)+24(6)+A28B(14), unde x(b) reprezinta numarul x … (ubb-programming-2026-678) |
| `cs_arrays_sorting` | 1-D arrays, searching, sorting | Care ar putea fi elementele unui vector astfel incat, aplicand metoda cautarii binare … (ubb-programming-2026-456) |
| `cs_matrices` | 2-D arrays | Se considera o matrice patratica de dimensiune n avand liniile si coloanele numerotate de … (unibuc-programming-2016-008) |
| `cs_strings` | strings | Se considera urmatoarea secventa de cod, in care variabila i este de tip intreg si … (unibuc-programming-2016-012) |
| `cs_recursion` | recursion, divide and conquer | Se considera algoritmul C(n, k), unde n, k sunt numere naturale, 0 ≤k < n < 102. … (ubb-programming-2026-832) |
| `cs_backtracking` | backtracking, generating combinatorial objects | Folosind metoda backtracking, se genereaza, pe rand, toate numerele pare de 4 cifre, … (ubb-programming-2026-867) |
| `cs_dynamic_programming` | dynamic programming | Se considera algoritmul ceFace(s, t, n, m), unde s si t sunt siruri de caractere cu … (ubb-programming-2026-735) |
| `cs_graphs_trees` | graphs and trees (theory and algorithms) | Cati dintre urmatorii vectori nu pot reprezenta vectorul de tati al unui arbore cu … (unibuc-programming-2018-027) |
| `cs_data_structures` | stacks, queues, linked lists, structs, files | Se considera o stiva si o coada initial vide. Se introduc pe rand in coada primele 5 … (unibuc-programming-2017-011) |
| `cs_other` | anything that fits none of the above (must stay < 5%) | Fie tipul de date unsigned long, reprezentat pe 32 de biti. Care dintre urmatoarele … (ubb-programming-2026-037) |

## Item type

Apply the rules in order; the first that matches wins.

1. `program`: any part asks to write a program, subprogram or pseudocode.
2. `multiple_choice`: answer options are given. Choosing a piece of code from a list is not writing it.
3. `proof`: every part asks to prove or show ("aratati ca", "demonstrati").
4. `problem`: everything else.

## Difficulty

| Level | Rule |
|---|---|
| 1 | Direct application of one formula or standard procedure, at most 2 steps |
| 2 | Several standard steps, or two concepts combined |
| 3 | Needs a non-standard idea, case analysis, or a multi-concept proof |

An exercise with sub-parts gets the level of its hardest part.

| Subject | Level | Example | Why |
|---|---|---|---|
| math | 1 | Determinantul matricei 3 6 2 4 este: A 0 B 1 C 2 D 3 E 4 (utcn-math-2025-177) | a 2×2 determinant: one formula |
| math | 1 | Sa se determine x 2 R, stiind ca numerele x 1; 2x + 1; 5x 1 formeaza, in … (uaic-math-2019-001) | the middle-term property of a progression, then a linear equation |
| math | 2 | Fie (an)n≥1 o progresie aritmetica astfel incat a5 + a10 = 70 si a1 + a2 + · · … (ubb-math-2025-015) | two formulas of a progression, then a linear system |
| math | 2 | Se da functia f : R →R, f(x) = ex(x2 + 6x + m), unde m este un parametru real. … (utcn-math-2025-404) | derivative of a product, then a condition on the discriminant |
| math | 3 | Sa presupunem ca exista numere complexe a, b, c, d ∈C diferite de zero, astfel … (ubb-math-2026-070) | needs the idea to multiply one equation by z and subtract the other |
| math | 3 | Fie I = Z e 0 ex ex + ee−x dx. Care dintre urmatoarele afirmatii sunt … (ubb-math-2026-1241) | needs the substitution x → e − x and adding the two forms of the integral |
| informatics | 1 | Ce valoare are expresia a/b/c*d-a pentru a = 36, b = 6, c = 3, d = 4? -38 -28 … (unibuc-programming-2015-043) | evaluates one expression |
| informatics | 1 | Fie variabila k care memoreaza un numar natural. Care dintre expresiile de mai … (ubb-programming-2026-011) | reads one logical condition |
| informatics | 2 | Se considera algoritmul f(x), unde x este numar intreg: Algorithm f(x) If x = 0 … (ubb-programming-2026-464) | traces a recursive call and tests divisibility for each option |
| informatics | 2 | Se considera urmatoarea secventa de cod, in care variabila i este de tip intreg … (unibuc-programming-2016-012) | traces a loop that changes the string it walks through |
| informatics | 3 | Fie multimea de litere A = {a, b, c, d, e, i}. Cu ajutorul metodei backtracking … (unibuc-programming-2019-057) | counts arrangements by cases on the number of vowels |
| informatics | 3 | Fie G graful neorientat cu multimea nodurilor V={1, 2, 3, ..., 23} si multimea … (unibuc-programming-2023-056) | turns common divisors into connected components, with cases for the primes |

## Damaged exercises

If the extraction damaged the text, label the exercise that was meant, as far as it can be recognised. If the subject itself is wrong, choose `math_other` or `cs_other`.
