"""Annotate the voting booklets (booklets_excel) with Stanza and write one CoNLL-U file per booklet (data/conllu)."""
import argparse
import difflib
import os
import re
from collections import Counter

import openpyxl
import stanza

PROCESSORS = "tokenize,mwt,pos,lemma"
LANGS = ("de", "fr", "it", "rm")

# romansh has no stable stanza model: it is split on spaces and punctuation marks
# lemma and pos stay empty ("_")
RM_TOKEN = re.compile(r"\w+|[^\w\s]")

# a tag this similar to a more frequent tag is taken as a typo of it
# the typos in the data score 0.95 to 0.97, different real tags at most 0.7
TAG_MATCH = 0.9

pipelines = {}
warnings = []


def get_pipeline(lang):
    """Return the Stanza pipeline for a language."""
    if lang not in pipelines:
        print(f"Loading the Stanza pipeline for '{lang}'")
        pipelines[lang] = stanza.Pipeline(lang=lang, processors=PROCESSORS, logging_level="warn")
    return pipelines[lang]


def warn(booklet, message):
    """Print a warning and keep it for the summary."""
    warnings.append((booklet, message))
    print(f"  Warning: {message}")


def cell_text(value):
    """Return a cell as stripped text, or an empty string."""
    return str(value).strip() if value is not None else ""


def tokenize_rm(text):
    """Return the CoNLL-U word lines of a Romansh cell and its number of words."""
    matches = list(RM_TOKEN.finditer(text))
    lines = []
    for n, m in enumerate(matches, start=1):
        # no space between this token and the next one
        glued = n < len(matches) and matches[n].start() == m.end()
        misc = "SpaceAfter=No" if glued else "_"
        lines.append("\t".join([str(n), m.group(), "_", "_", "_", "_", "_", "_", "_", misc]))
    return "\n".join(lines), len(matches)


def drop_space_after(word_lines):
    """Remove SpaceAfter=No from the last word line."""
    *rest, last = word_lines.split("\n")
    cols = last.split("\t")
    cols[9] = "|".join(m for m in cols[9].split("|") if m != "SpaceAfter=No") or "_"
    return "\n".join(rest + ["\t".join(cols)])


def collect_tags(paths):
    """Return how often each tag occurs in the given booklets."""
    counts = Counter()
    for path in paths:
        sheet = openpyxl.load_workbook(path, read_only=True).worksheets[0]
        rows = list(sheet.iter_rows(values_only=True))
        header = [cell_text(x) for x in rows[0]]
        tag_idx = next(i for i, x in enumerate(header) if x in ("tag", "tags"))
        counts.update(cell_text(row[tag_idx]) for row in rows[1:] if row and cell_text(row[tag_idx]))
    return counts


def find_tag_fixes(counts):
    """Return the tags that look like typos of a more frequent tag, with their correction."""
    fixes = {}
    for tag in counts:
        scores = [(difflib.SequenceMatcher(None, tag, other).ratio(), other)
                  for other in counts if counts[other] > counts[tag]]
        if scores:
            score, other = max(scores)
            if score >= TAG_MATCH:
                fixes[tag] = other
                print(f"Tag '{tag}' ({counts[tag]} rows) looks like a typo of '{other}' ({counts[other]} rows)")
    return fixes


def read_rows(path, booklet, tag_fixes):
    """Return the rows of a booklet as dicts with tag, scan and one text per language."""
    sheet = openpyxl.load_workbook(path, read_only=True).worksheets[0]
    rows = list(sheet.iter_rows(values_only=True))
    # columns found by name
    header = [cell_text(x) for x in rows[0]]
    tag_idx = next(i for i, x in enumerate(header) if x in ("tag", "tags"))
    date_idx = header.index("date")
    scan_idx = header.index("scan (y/n)")
    lang_idx = {lang: header.index(lang) for lang in LANGS}

    result = []
    wrong_dates = []
    for n, row in enumerate(rows[1:], start=2):
        row = list(row) + [None] * (len(header) - len(row))
        if all(cell_text(x) == "" for x in row):
            # empty excel row
            continue
        texts = {lang: cell_text(row[i]) for lang, i in lang_idx.items()}
        if not any(texts.values()):
            warn(booklet, f"Row {n} has no text in any language, skipped")
            continue
        tag = cell_text(row[tag_idx])
        if not tag:
            warn(booklet, f"Row {n} has no tag")
        elif tag in tag_fixes:
            warn(booklet, f"Row {n} has tag '{tag}', corrected to '{tag_fixes[tag]}'")
            tag = tag_fixes[tag]
        date = cell_text(row[date_idx])[:10]
        if date and date != booklet:
            wrong_dates.append(n)
        result.append({"tag": tag, "scan": cell_text(row[scan_idx]), "texts": texts})
    if wrong_dates:
        warn(booklet, f"{len(wrong_dates)} rows have a date other than {booklet} (first: row {wrong_dates[0]}), "
                      f"the file name date is used")
    return result


def annotate_booklet(rows, booklet):
    """Return the CoNLL-U text of a booklet, with its number of sentences and words."""
    # sentences of each cell, as (text, word lines, number of words)
    # one stanza document per cell
    cell_sentences = {}
    for lang in LANGS:
        cells = [(i, row["texts"][lang]) for i, row in enumerate(rows) if row["texts"][lang]]
        if not cells:
            print(f"  Column '{lang}' is empty")
            continue
        if lang == "rm":
            # no sentence splitting, so each cell is one sentence
            for i, text in cells:
                cell_sentences[(i, lang)] = [(text, *tokenize_rm(text))]
            continue
        annotated = get_pipeline(lang)([stanza.Document([], text=text) for _, text in cells])
        for (i, _), doc in zip(cells, annotated):
            sentences = [(s.text, "{:c}".format(s), len(s.words)) for s in doc.sentences]  # word lines formatted by stanza
            # stanza marks the last word of a cell with SpaceAfter=No because the cell text ends there
            text, word_lines, n = sentences[-1]
            sentences[-1] = (text, drop_space_after(word_lines), n)
            cell_sentences[(i, lang)] = sentences

    lines = [f"# newdoc id = {booklet}", f"# newdoc date = {booklet}", ""]
    n_sentences = n_words = 0
    for i, row in enumerate(rows):
        lines.append(f"# newalign id = {i + 1}")
        if row["tag"]:
            lines.append(f"# newalign tag = {row['tag']}")
        lines.append(f"# newalign scan = {row['scan']}")
        for lang in LANGS:
            # an empty cell gets no segment
            sentences = cell_sentences.get((i, lang), [])
            for j, (text, word_lines, n) in enumerate(sentences):
                n_sentences += 1
                n_words += n
                if j == 0:
                    lines.append(f"# newpar lang = {lang}")
                # a few cells contain line breaks, which would break the comment line
                text = text.replace("\n", " ")
                lines += [
                    f"# sent_id = {booklet}-{n_sentences}",
                    f"# text = {text}",
                    f"# lang = {lang}",
                    word_lines,
                    "",
                ]
    return "\n".join(lines) + "\n", n_sentences, n_words


def convert_booklet(path, out_dir, tag_fixes):
    booklet = os.path.basename(path).removesuffix(".xlsx")
    out_path = os.path.join(out_dir, f"{booklet}.conllu")
    if os.path.isfile(out_path):
        print(f"Skipped booklet {booklet} ({out_path} already exists)")
        return
    print(f"Booklet {booklet}")
    rows = read_rows(path, booklet, tag_fixes)
    text, n_sentences, n_words = annotate_booklet(rows, booklet)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"  Annotated booklet {booklet}: {len(rows)} rows, {n_sentences} sentences, {n_words} words")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", "-i", action="append", default=[],
                    help="Booklet file to annotate")
    ap.add_argument("--excel", default="booklets_excel", help="Folder with the booklet Excel files (default: booklets_excel)")
    ap.add_argument("--out", "-o", default="data/conllu", help="Output folder (default: data/conllu)")
    ap.add_argument("--no-tag-fix", action="store_true", help="Keep tags as they are, without correcting typos")
    args = ap.parse_args()

    all_paths = sorted(
        os.path.join(args.excel, f) for f in os.listdir(args.excel)
        # ignore temporary Excel files created by Excel when a file is open (~$)
        if f.endswith(".xlsx") and not f.startswith("~$")
    )
    # the tag list is always built from all booklets, also when only some are annotated
    tag_fixes = {} if args.no_tag_fix else find_tag_fixes(collect_tags(all_paths))
    os.makedirs(args.out, exist_ok=True)
    for path in args.input or all_paths:
        convert_booklet(path, args.out, tag_fixes)

    booklets = {b for b, _ in warnings}
    print(f"Done: {len(warnings)} warnings in {len(booklets)} booklets")


if __name__ == "__main__":
    main()
