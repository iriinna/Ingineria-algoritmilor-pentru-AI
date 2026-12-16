# RO-Admitere

Set de date cu exercitii de matematica si informatica de la admiterea in universitatile din Romania: 5.985 de exercitii din 257 de documente, 2002–2026. Depozitul contine datele, codul care le construieste, etichetarea si statisticile.

| Universitate | Exercitii | Surse |
|---|---|---|
| UBB, Facultatea de Matematica si Informatica | 3.201 | cs.ubbcluj.ro |
| UTCN, Automatica si Calculatoare | 1.010 | admitereonline.utcluj.ro |
| UniBuc, FMI | 734 | fmi.unibuc.ro si folderele Google Drive la care trimite |
| UPB | 705 | physics.pub.ro, admiterepoli.com, mateinfo.ro, acs.pub.ro, etti.pub.ro, admitere.pub.ro |
| UAIC, FII | 171 | info.uaic.ro |
| ASE, CSIE | 164 | ase.ro |

4.082 exercitii sunt de matematica si 1.903 de informatica. Fizica nu este inclusa. Numaratoarea completa: [reports/counts.md](reports/counts.md).

Enunturile apartin universitatilor si sunt folosite in scop educational si de cercetare, cu citarea sursei.

## Fisiere

| Fisier | Continut | Schema |
|---|---|---|
| `data/corpus.jsonl` | un exercitiu pe linie | `schemas/corpus.schema.json` |
| `data/dup_members.jsonl` | copiile eliminate, cu exercitiul pastrat | `schemas/dup_members.schema.json` |
| `data/answers.jsonl` | raspunsuri si rezolvari | `schemas/answers.schema.json` |
| `data/annotated.jsonl` | corpusul cu tema, tip si dificultate | `schemas/annotated.schema.json` |

Verificarea tuturor fisierelor: `python -m pipeline.validate`.

PDF-urile nu sunt in depozit. Arhiva `raw_pdfs.zip` (facuta cu `python -m pipeline.package`) se dezarhiveaza in `data/raw/`; contine toate PDF-urile corpusului, iar fara ea nu merg legaturile catre PDF din fisierele de adnotare.

## Instalare

Python 3.11, din radacina depozitului:

```
pip install -r requirements.txt
```

## Reconstruirea corpusului

Porneste din `raw_pdfs.zip`, dezarhivata in `data/raw/` (sau de la o descarcare noua, vezi [examcrawler/README.md](examcrawler/README.md)). Extragerea foloseste Tesseract, cu limba romana, pentru paginile scanate.

```
mkdir -p examcrawler/data examcrawler/reports
cp -r data/raw examcrawler/data/raw
cp data/raw/download_manifest.jsonl examcrawler/reports/
cd examcrawler
python -m examcrawler extract
python -m examcrawler build-dataset
python -m examcrawler validate
cd ..
python -m pipeline.schemas
python -m pipeline.build
python -m analysis.stats
python -m pipeline.validate
python -m pipeline.pii
```

## Etichetarea si statisticile

Ordinea conteaza. Temele, tipurile si dificultatile sunt **etichete automate**, date de un model de limbaj dupa `annotation/guide_v1.md`, si nu au fost verificate de om. La fel, verificarea duplicatelor si auditul extragerii sunt automate.

| Pas | Comanda |
|---|---|
| Verificarea duplicatelor si a extragerii | `python -m pipeline.dup_check report`, `python -m pipeline.audit report` |
| Etichetarea | `python -m pipeline.llm_annotate` (aceeasi comanda continua o rulare oprita; `--partial` salveaza ce s-a etichetat pana acum) |
| Stabilitatea etichetelor | `python -m pipeline.label_agreement` |
| Corpusul cu etichete si statisticile | `python -m pipeline.annotate`, apoi `python -m analysis.run_all` |

Cu variabila `RO_ADMITERE_HOME` toate comenzile lucreaza pe o alta copie a folderelor `data`, `annotation`, `reports` si `config`, utila pentru probe.

## Rezultate

| Task | Stare | Raport |
|---|---|---|
| Exercitii repetate | 659 de grupuri de duplicate apropiate, niciunul intre doua universitati | [reports/stats.md](reports/stats.md) |
| Pozitia raspunsului corect | nicio abatere de la uniform la grilele cu 4 variante (n = 496, p = 0,735) | [reports/stats.md](reports/stats.md) |
| Extragerea textului | 56 din 100 de exercitii au cel putin o problema, cel mai des o formula stricata | [reports/audit_100.md](reports/audit_100.md) |
| Teme si dificultate pe universitati si ani | etichete automate pentru toata matematica si pentru 1.040 din 1.903 exercitii de informatica; dificultatea medie creste in timp la UniBuc (ρ = 0,345) | [reports/stats.md](reports/stats.md) |

Toate numerele calculate sunt si in `reports/datasheet_numbers.json`.
