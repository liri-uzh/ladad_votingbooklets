# Swiss Voting Booklets

Swiss federal voting booklets (1977–2026) imported into the LiRI Corpus Platform (LCP). The booklets are in German, French, Italian and, for some years, Romansh. The translations are aligned by paragraph.

This resource was produced as part of LaDaD (Language Data Across Disciplines), a one-year project (January–December 2026) co-funded through the swissuniversities Open Science II programme. LaDaD, coordinated by CLARIN-CH, aims to strengthen Open Research Data practices in Switzerland for everyone working with language data. It combines community building with training: it surveys current practices, identifies skill gaps, and develops open, reusable training materials covering the whole data life cycle. You can read more about the project at https://clarin-ch.ch/about/projects/ladad/.

```
pip install -r requirements.txt
```

## Input

The Excel sheets are from the [VotingBooklets-Manual](https://huggingface.co/datasets/eljuanina/VotingBooklets-Manual) dataset on Hugging Face. There is one file per voting date in `booklets_excel/`, named `YYYY-MM-DD.xlsx`. Only the first sheet is read. The first row has the column names:

- `tag`: part of the booklet (e.g. `COVER`, `VOTE_TEXT`, `FEDERAL_COUNCIL_OPINION`)
- `date`: date of the vote (not used, the date comes from the file name)
- `scan (y/n)`: if the booklet was scanned with OCR
- `de`, `fr`, `it`, `rm`: the text in each language

Each row is one paragraph or heading with its translations. Cells that have no text in one of the languages are left empty.

## Scripts

`excel_to_conllu.py` annotates the booklets with Stanza (tokenize, mwt, pos, lemma) and writes one CoNLL-U file per booklet to `data/conllu/`. Romansh is split on spaces and punctuation marks, lemma and POS are left empty. Tags that are very close to a more frequent tag are corrected as typos, `--no-tag-fix` skips this. The script prints a message for rows without a tag or text and for empty language columns. Existing CoNLL-U files are skipped.

```
python excel_to_conllu.py
```

`conllu_to_lcp.py` builds the LCP files in `data/lcp/` from the CoNLL-U files. In German lemmas, ß is replaced by ss.

```
python conllu_to_lcp.py
lcpcli -c data/lcp --check-only
```

## Corpus structure

```
Booklet (document)              name (the date), year, month, day
└── Alignment (one Excel row)   tag (part of the booklet), scan (y / n)
    └── Segment (one cell)      lang (de / fr / it / rm), tag (same as Alignment)
        └── Token               form, lemma, upos, xpos, feats, form_low, lemma_low, spaceAfter
            Mwu                 2+ tokens as one word (du = de + le): form, lemma, upos, xpos, feats
```

Empty cells get no Segment, so one can query for example all rows with German but no French text.

## Sample query

All German segments with no Romansh text:

```
Alignment a

Segment@a s_de
    lang = "de"

NOT EXISTS
    Segment@a s_rm
        lang = "rm"

res => plain
    context
        s_de
    entities
        *
```
