# Derived fields

5985 items. Null values per field:

| Field | Null | Share |
|---|---|---|
| `id` | 0 | 0.0% |
| `text` | 0 | 0.0% |
| `subject` | 0 | 0.0% |
| `university` | 0 | 0.0% |
| `faculty` | 0 | 0.0% |
| `year` | 0 | 0.0% |
| `exam_type` | 0 | 0.0% |
| `source_url` | 905 | 15.1% |
| `doc_file` | 0 | 0.0% |
| `page` | 60 | 1.0% |
| `extraction` | 0 | 0.0% |
| `has_options` | 0 | 0.0% |
| `options` | 709 | 11.8% |
| `answer` | 5342 | 89.3% |
| `solution` | 5585 | 93.3% |
| `points` | 5924 | 99.0% |
| `near_dup_group` | 4848 | 81.0% |
| `group_size` | 0 | 0.0% |
| `group_universities` | 0 | 0.0% |

## Items with detected answer options

| University | Subject | Items | With options |
|---|---|---|---|
| ASE | math | 164 | 163 |
| UAIC | informatics | 103 | 45 |
| UAIC | math | 68 | 16 |
| UBB | informatics | 1364 | 1281 |
| UBB | math | 1837 | 1672 |
| UPB | informatics | 64 | 53 |
| UPB | math | 641 | 524 |
| UTCN | math | 1010 | 998 |
| UniBuc | informatics | 372 | 275 |
| UniBuc | math | 362 | 249 |

## Checks (15 Dec 2026)

* `exam_type`: all 14 documents classed as mock and 20 random ones classed as admission were opened. Two
  UniBuc 2015 papers were mock by mistake (the word "exemplu" is in their first exercise) and are fixed in
  `config/exam_type_overrides.csv`.
* `has_options` and `year`: 30 of 30 random items (seed 42) agree with the rule, that is, with the markers and
  the year printed in the text. The rule cannot see options whose letters were lost: 2 of the 30 items are
  scanned UPB questions with unreadable option letters and have `has_options = false`. The same holds for most
  UniBuc CTI informatics papers of 2015-2017, whose PDFs store the letters apart from the options.
