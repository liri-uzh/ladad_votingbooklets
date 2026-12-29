"""Convert the booklet CoNLL-U files (data/conllu) into LCP files (data/lcp).

Structure: Booklet (document) > Alignment (one Excel row) > Segment (one language cell) > Token (and Mwu for multi-word tokens).

Requires lcpcli.

Usage:
    python3 conllu_to_lcp.py
"""
import argparse
import datetime
import json
import os
import re

from lcpcli.builder import Corpus

CORPUS_NAME = "Voting booklets"
AUTHORS = "UZH LiRI"
DESCRIPTION = ("Collection of Swiss federal voting booklets from 1977 to 2026, "
               "in German, French, Italian and Romansh.")

# comment lines, e.g. "# newalign tag = COVER" or "# lang = de"
COMMENT_RGX = re.compile(r"^# (\w+)(?: (\w+))? = (.*)$")
CONLL_TOK_RGX = re.compile("^[0-9]+(-[0-9]+)?\t")

CONLLU_COLUMNS = (
    "ID",
    "FORM",
    "LEMMA",
    "UPOS",
    "XPOS",
    "FEATS",
    "HEAD",
    "DEPREL",
    "DEPS",
    "MISC",
)

# sample query
SAMPLE_QUERY = """# Find all German segments with no Romansh equivalent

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
        *"""


def misc_to_dict(input: str):
    ret: dict = {}
    if not input:
        return ret
    for pair in input.split("|"):
        if "=" not in pair:
            continue
        k, v = [x.strip() for x in pair.split("=", 1)]
        if not k:
            continue
        ret[k] = v
    return ret


def normalize_lemma(lemma):
    """Return the lemma in Swiss spelling (ss instead of ß) because stanza is inconsistent."""
    return lemma.replace("ß", "ss") if lemma else lemma


def token_attributes(token_dict, is_mwu=False):
    token_attributes = {x: token_dict.get(x) for x in ("lemma", "upos", "xpos")}
    token_attributes["lemma"] = normalize_lemma(token_attributes["lemma"])
    if not is_mwu:
        token_attributes["form_low"] = token_dict.get("form", "").lower()
        token_attributes["lemma_low"] = (token_attributes["lemma"] or "").lower()
    feats = misc_to_dict(token_dict.get("feats") or "")
    misc = misc_to_dict(token_dict.get("misc") or "")
    token_attributes["feats"] = feats or dict()
    if misc and "SpaceAfter" in misc:
        token_attributes["spaceAfter"] = "0" if misc["SpaceAfter"] == "No" else "1"
    return {k: v for k, v in token_attributes.items() if v is not None}


def make_segment(alignment, cell):
    """Make a segment from the sentences of one cell, with its tokens and multi-word tokens."""
    segment_attrs = {"lang": cell["lang"]}
    if cell["tag"]:
        segment_attrs["tag"] = cell["tag"]
    s = alignment.Segment(**segment_attrs)
    # a cell can have several sentences, each numbering its words from 1
    made_tokens = []
    for tokens, _ in cell["sentences"]:
        made_tokens.append({t.get("id"): s.Token(t.get("form") or "_", **token_attributes(t)) for t in tokens})
    s.make()
    for (_, mwts), made in zip(cell["sentences"], made_tokens):
        for mwt in mwts:
            start, end = [int(i) for i in mwt.get("id", "").split("-")]
            mwt_tokens = [made[str(n)] for n in range(start, end + 1)]
            mwu = s.Mwu(form=mwt.get("form", ""), **token_attributes(mwt, is_mwu=True))
            mwu.add(*mwt_tokens)
            mwu.make(clear=True)
    s.clear()


def read_booklet(conllu_path):
    """Return the date and the alignments of a booklet CoNLL-U file."""
    date = None
    alignments = []
    tokens = []
    mwts = []
    with open(conllu_path, encoding="utf-8") as conllu_input:
        for line in conllu_input:
            line = line.strip()
            comment = COMMENT_RGX.match(line)
            # COMMENTS
            if comment:
                prefix, attr, val = comment.groups()
                if prefix == "newdoc" and attr == "date":
                    date = val
                elif prefix == "newalign":
                    if attr == "id":
                        alignments.append({"tag": None, "scan": None, "cells": []})
                    elif attr in ("tag", "scan"):
                        alignments[-1][attr] = val
                elif prefix == "newpar" and attr == "lang":
                    # the alignment tag is also stored on its segments
                    alignments[-1]["cells"].append({"lang": val, "tag": alignments[-1]["tag"], "sentences": []})
                continue
            # TOKEN
            if CONLL_TOK_RGX.match(line):
                split_line = ["" if x.strip() == "_" else x.strip() for x in line.split("\t")]
                token_dict = {c.lower(): split_line[n] for n, c in enumerate(CONLLU_COLUMNS)}
                if "-" in token_dict["id"]:
                    mwts.append(token_dict)
                else:
                    tokens.append(token_dict)
                continue
            # EMPTY LINE: end of a sentence
            if tokens:
                alignments[-1]["cells"][-1]["sentences"].append((tokens, mwts))
                tokens = []
                mwts = []
    if tokens:
        alignments[-1]["cells"][-1]["sentences"].append((tokens, mwts))
    return date, alignments


def process_booklet(c, conllu_path):
    """Make one booklet from its CoNLL-U file."""
    date, alignments = read_booklet(conllu_path)
    year, month, day = [int(x) for x in date.split("-")]
    booklet = c.Booklet(name=date, year=year, month=month, day=day)
    n_segments = 0
    for al in alignments:
        alignment_attrs = {k: al[k] for k in ("tag", "scan") if al[k]}
        alignment = booklet.Alignment(**alignment_attrs)
        for cell in al["cells"]:
            make_segment(alignment, cell)
            n_segments += 1
        alignment.make(clear=True)
    booklet.make(clear=True)
    print(f"Made booklet {date}: {len(alignments)} alignments, {n_segments} segments")


def create_corpus(input_path, output_path, tmp_dir=""):
    # the date the corpus is made
    date = datetime.date.today().strftime("%d.%m.%Y")
    c = Corpus(CORPUS_NAME, document="Booklet", segment="Segment", token="Token",
               authors=AUTHORS, description=DESCRIPTION, date=date, tmp_dir=tmp_dir or None)
    for f in sorted(os.listdir(input_path)):
        if f.endswith(".conllu"):
            process_booklet(c, os.path.join(input_path, f))

    os.makedirs(output_path, exist_ok=True)
    c.make(output_path)

    # add the sample query to the corpus configuration
    config_path = os.path.join(output_path, "config.json")
    with open(config_path, encoding="utf-8") as config_input:
        config = json.load(config_input)
    config["meta"]["sample_query"] = SAMPLE_QUERY
    with open(config_path, "w", encoding="utf-8") as config_output:
        json.dump(config, config_output, indent=4, ensure_ascii=False)
    print(f"Corpus made in {output_path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", "-i", default="data/conllu", help="Folder with the CoNLL-U files (default: data/conllu)")
    ap.add_argument("--output", "-o", default="data/lcp", help="Output folder for the LCP files (default: data/lcp)")
    ap.add_argument("--tmp", "-t", default="", help="Folder for the temporary files (default: the system's)")
    args = ap.parse_args()
    create_corpus(args.input, args.output, tmp_dir=args.tmp)


if __name__ == "__main__":
    main()
