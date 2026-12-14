# Extraction audit

Automatic check with a language model, against the PDF pages. A formula counts as broken when its structure or an exponent that matters is lost, or when an operator became a letter (the integral sign read as Z); an exponent lost only in a bound (10^5 read as 105) is not counted. An exercise without the statement it shares with its neighbours counts as a split error.

100 crawled items, stratified by university with at least 10 each, seed 42. Rates with 95% Wilson intervals; small universities are over-represented, so the rates describe this sample, not the corpus exactly.

| Problem | Rate |
|---|---|
| split_error | 16.0% [10.1%, 24.4%] (16/100) |
| ocr_error | 19.0% [12.5%, 27.8%] (19/100) |
| formula_broken | 41.0% [31.9%, 50.8%] (41/100) |
| figure_missing | 1.0% [0.2%, 5.5%] (1/100) |
| wrong_subject | 0.0% [0.0%, 3.7%] (0/100) |
| any_error | 56.0% [46.2%, 65.3%] (56/100) |

## UPB and the exercises read by OCR

| Problem | UPB (n=10) | read by OCR (n=11) |
|---|---|---|
| split_error | 0.0% [0.0%, 27.8%] (0/10) | 18.2% [5.1%, 47.7%] (2/11) |
| ocr_error | 90.0% [59.6%, 98.2%] (9/10) | 100.0% [74.1%, 100.0%] (11/11) |
| formula_broken | 100.0% [72.2%, 100.0%] (10/10) | 90.9% [62.3%, 98.4%] (10/11) |
| figure_missing | 0.0% [0.0%, 27.8%] (0/10) | 0.0% [0.0%, 25.9%] (0/11) |
| wrong_subject | 0.0% [0.0%, 27.8%] (0/10) | 0.0% [0.0%, 25.9%] (0/11) |

## Problems per university

| University | Items | split_error | ocr_error | formula_broken | figure_missing | wrong_subject |
|---|---|---|---|---|---|---|
| ASE | 10 | 1 | 2 | 10 | 0 | 0 |
| UAIC | 10 | 1 | 6 | 6 | 0 | 0 |
| UBB | 46 | 7 | 0 | 9 | 1 | 0 |
| UPB | 10 | 0 | 9 | 10 | 0 | 0 |
| UTCN | 14 | 6 | 0 | 5 | 0 | 0 |
| UniBuc | 10 | 1 | 2 | 1 | 0 | 0 |

## Comments

| Item | Comment |
|---|---|
| ubb-programming-2026-186 | exponent lost only in a bound, not counted |
| ubb-programming-2026-376 | the algorithm is missing |
| utcn-math-2025-074 | the law * is missing; the statement of the next exercises is attached |
| uaic-math-2025-008 | two exercises merged; matrix A cut |
| ubb-programming-2024-054 | exponent lost only in a bound, not counted |
| utcn-math-2025-689 | shared statement (f) missing |
| ubb-programming-2026-601 | exponent lost only in a bound, not counted |
| utcn-math-2025-844 | shared statement (f) missing |
| ubb-programming-2016-006 | sub-question without the problem |
| ubb-programming-2026-247 | the tree is missing, only its numbers are left |
| unibuc-programming-2016-027 | part of exercise 12 merged in |
| ase-math-2026-006 | exercises 6-10 merged |
| utcn-math-2025-640 | shared statement (u) missing |
| ubb-programming-2026-288 | exponent lost only in a bound, not counted |
| ubb-programming-2026-588 | only one bullet of the statement |
| ubb-math-2023-020 | shared statement (f) missing |
| utcn-math-2025-949 | shared statement (OACB) missing |
| ubb-programming-2010-003 | algorithm of another problem attached |
| ubb-math-2013-017 | sub-question without the matrix A(x) |
| ubb-math-2019-024 | cut after the first sentence |
| utcn-math-2025-676 | shared statement (the law) missing |
| ubb-programming-2026-575 | exponent lost only in a bound, not counted |
| ubb-programming-2026-705 | exponent lost only in a bound, not counted |
| ubb-programming-2026-127 | exponent lost only in a bound, not counted |
