#!/usr/bin/env python3
"""Utility functions for TRS file processing.

Provides helper functions for random sampling, JSON parsing, Named Entity
pre-annotation, language tag insertion, TRS corrections, and report generation.
"""

import csv
import json
import os
import random
import re
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ElementTree

from .parser import TRSParser

random.seed(42)
script_dir = os.path.dirname(__file__)


# ----------
def parse_json(json_input):
    """Parse a JSON file into a Python dictionary.

    Args:
        json_input: Path to the JSON file.

    Returns:
        The parsed JSON data as a Python dictionary.
    """
    with open(json_input, encoding="utf-8") as f:
        return json.load(f)


def tmp_report(trs_input, section_type="report"):
    """Generate a validation report for sections of the given type.

    Extracts the specified section type from the TRS, validates it, and
    produces a TSV report listing segments longer than 10s and pauses
    longer than 0.5s.

    Args:
        trs_input: A :class:`TRSParser` instance for the input TRS file.
        section_type: The section ``type`` attribute to analyse. Defaults
            to ``"report"``.
    """
    trs_tmp = TRSParser.trs_tmp(trs_input, section_type)
    folder_out = trs_input.corpus
    tab_out = os.path.join(trs_input.filepath, "tmp", f"summary_report-{folder_out}.tsv")
    for t in trs_tmp:
        t = TRSParser(t, lang=trs_input.lang)
        TRSParser.validate_trs(t)
        seg_tot = t.contents[0]["totalSegments"]
        nb_silence_ok, nb_silence_no, nb_speech_ok, nb_speech_no = 0, 0, 0, 0
        silence_ok, silence_no, speech_ok, speech_no = [], [], [], []
        for seg_id in range(1, seg_tot + 1):
            seg_test = t.contents[seg_id]
            if seg_test["content"] == "[nontrans]":
                if seg_test["duration"] >= 0.6:
                    nb_silence_no += 1
                    silence_no.append(seg_test)
                else:
                    nb_silence_ok += 1
                    silence_ok.append(seg_test)
            else:
                if seg_test["duration"] < 11:
                    nb_speech_ok += 1
                    speech_ok.append(seg_test)
                else:
                    nb_speech_no += 1
                    speech_no.append(seg_test)
        try:
            open(tab_out).close()
        except FileNotFoundError:
            with open(tab_out, "w", encoding="utf-8") as f:
                f.write(
                    "file_name\tdur_tot\tdur_section\tseg_type\tseg_dur\tseg_start\tseg_end\tnb_token\tcontent"
                )
        with open(tab_out, "a", encoding="utf-8") as f_tsv:
            print(f"Pauses longer than 0.5 s -> {nb_silence_no}")
            for x in silence_no:
                f_tsv.write(
                    f"\n{t.filename}\t{trs_input.file_duration}\t{t.section_duration}\tsilence\t{x['duration']}\t{x['xmin']}\t{x['xmax']}\t{x['tokens']}\t{x['content']}"
                )
            print(f"Segments longer than 10 s -> {nb_speech_no}")
            for y in speech_no:
                f_tsv.write(
                    f"\n{t.filename}\t{trs_input.file_duration}\t{t.section_duration}\tspeech\t{y['duration']}\t{y['xmin']}\t{y['xmax']}\t{y['tokens']}\t{y['content']}"
                )

    return


def create_update_dict_ne(table_info, ne_dict, ne_origin):
    """Create or update a Named Entity dictionary for pre-annotation.

    Reads extracted NE data from a TSV file and merges it into a JSON-based
    NE dictionary. If the JSON file does not exist, a new one is created.

    Args:
        table_info: Path to the NE extraction TSV file.
        ne_dict: Path to the JSON-based NE dictionary file.
        ne_origin: Name of the data source (appended to the sources list).

    Returns:
        The updated NE dictionary (mapping content strings to NE class names).
    """
    try:
        ne_set = parse_json(ne_dict)
        ne_dict_data = ne_set[1]
        ne_sources = ne_set[0]
        if ne_origin not in ne_sources:
            ne_sources.append(ne_origin)
            print(f"\N{CARD FILE BOX} Updating existing NE dict {ne_dict}...")
    except FileNotFoundError:
        ne_sources, ne_dict_data = [ne_origin], {}
        print(f"\N{CARD FILE BOX} Creating NE dict {ne_dict}...")
    # print(neDict) #DEBUG
    tsv_input = open(table_info, encoding="utf-8").read()  # noqa: SIM115
    tsv_list = tsv_input.split("\n")
    for i in tsv_list[1:-2]:
        # file_name timecode NE_rank NE_type NE_content
        ne_type, ne_content = i.split("\t")[3], i.split("\t")[4]
        if ne_content in ne_dict_data and ne_type != ne_dict_data[ne_content]:
            print(
                f"\N{WARNING SIGN} found new class '{ne_content}' :"
                f" {ne_dict_data[ne_content]} vs. {ne_type}\n{i}"
            )
        else:
            ne_dict_data[ne_content] = ne_type
    ne_set = [ne_sources, ne_dict_data]
    with open(ne_dict, "w", encoding="utf-8") as f:
        f.write(json.dumps(ne_set))

    return ne_dict_data


def add_lang_tag(
    input_trs: TRSParser,
    json_dict_path: Path,
    lang_to_add: str,
):
    """Add language tags to all transcription segments in a TRS file.

    Wraps each non-silence, non-language-tagged segment with
    ``<Event type="language">`` begin/end tags using the specified language.
    Also remaps existing language tags via the JSON dictionary if provided.

    Args:
        input_trs: A :class:`TRSParser` instance for the input TRS file.
        json_dict_path: Path to a JSON file mapping existing language tags
            to their canonical codes.
        lang_to_add: Language code string to use for the new tags.
    """
    try:
        dicolang = parse_json(json_dict_path)
    except FileNotFoundError:
        dicolang = {}
    output_trs = ""
    with open(input_trs.input_trs, encoding="utf-8") as f:
        trs = f.read()
    trs_list = trs.split("\n")
    seen_sync = 0
    prev_nontrans = False
    prev_other_lang = False
    for line_id in range(len(trs_list)):
        line = trs_list[line_id]
        if re.search("<Sync.*", line):
            seen_sync += 1
            if seen_sync > 1 and not prev_other_lang:
                line = f'<Event desc="{lang_to_add}" type="language" extent="end"/>\n{line}'
            if "nontrans" in trs_list[line_id + 1]:
                prev_nontrans = True
            elif "<Event" and "language" in trs_list[line_id + 1]:
                prev_other_lang = True
            else:
                line = f'{line}\n<Event desc="{lang_to_add}" type="language" extent="begin"/>'
                prev_nontrans = False
                prev_other_lang = False
        elif re.search("</Turn>", line):
            seen_sync = 0
            if not prev_nontrans and not prev_other_lang:
                line = f'<Event desc="{lang_to_add}" type="language" extent="end"/>\n{line}'
        elif re.search("<Event.*", line):
            et_s = ElementTree.fromstring(line)
            if et_s.attrib["type"] == "language":
                lang_s = et_s.attrib["desc"]
                ext_s = et_s.attrib["extent"]
                if lang_s in dicolang:
                    line = f'<Event desc="{dicolang[lang_s]}" type="language" extent="{ext_s}"/>'
        output_trs += f"{line}\n"
    path_out = os.path.join(input_trs.filepath, "lang")
    os.makedirs(path_out, exist_ok=True)
    file_output = os.path.join(path_out, f"{input_trs.filename}.trs")
    with open(file_output, "w", encoding="utf-8") as f_out:
        f_out.write("".join(output_trs))

    return


## Ad hoc correction functions ---------------
def turn_difference_trs(input_trs: TRSParser):
    """Compare a TRS file with its twin for segmentation differences.

    Loads the twin TRS from the ``twins/`` subdirectory and prints any
    differences in segment start or end times.

    Args:
        input_trs: A :class:`TRSParser` instance for the input TRS file.
    """
    twin_trs_path = os.path.join(input_trs.filepath, "twins", f"{input_trs.filename}.trs")
    twin_trs = TRSParser(twin_trs_path)
    print(
        f"\N{ABACUS} Searching for segmentation differences between"
        f" {input_trs.filename} and {twin_trs.filename}"
    )
    for s in input_trs.contents:
        if s in [0, "NE"]:
            pass
        else:
            input_s = input_trs.contents[s]
            twin_s = twin_trs.contents[s]
            if input_s["xmin"] != twin_s["xmin"]:
                print(
                    f"Difference found in starting of segment {s} ->"
                    f" {input_s['xmin']} vs. {twin_s['xmin']}"
                )
            if input_s["xmax"] != twin_s["xmax"]:
                print(
                    f"Difference found in ending of segment {s} ->"
                    f" {input_s['xmax']} vs. {twin_s['xmax']}"
                )

    return


def trs_empty_space_before_ne(input_trs: TRSParser):
    """Insert a space before each Named Entity annotation in the TRS.

    Ensures proper tokenization by adding a space character before
    ``<Event type="entities" extent="begin">`` tags and after
    ``<Event type="entities" extent="end">`` tags.

    Args:
        input_trs: A :class:`TRSParser` instance for the input TRS file.
    """
    output_trs = ""
    with open(input_trs.input_trs, encoding="utf-8") as f:
        trs = f.read()
    trs_list = trs.split("\n")
    print(f"\N{LINKED PAPERCLIPS} Correcting {input_trs.filename}")
    for line_id in range(len(trs_list)):
        line = trs_list[line_id]
        if len(line) == 0 or re.search("<.*>", line):
            pass
        else:
            line_succ = trs_list[line_id + 1]
            line_prec = trs_list[line_id - 1]
            if re.search("<Event.*entities.*", line_succ) and re.search(
                'extent="begin"', line_succ
            ):
                line = line + " "
            if (
                re.search("<Event.*entities.*", line_prec)
                and re.search('extent="end"', line_prec)
                and line[0] not in [",", "."]
            ):
                line = " " + line
        line = line.replace("  ", " ")
        output_trs += f"{line}\n"
    path_correction = os.path.join(input_trs.filepath, "corrections", "NE")
    os.makedirs(path_correction, exist_ok=True)
    file_output = os.path.join(path_correction, f"{input_trs.filename}.trs")
    with open(file_output, "w", encoding="utf-8") as f_txt:
        f_txt.write("".join(output_trs))

    return


def correction_la(input_trs: TRSParser):
    """Correct sentences ending with ``"là"`` to ``"la"``.

    Reads the TXT export of the TRS and replaces the accented form ``"là"``
    with ``"la"`` at the end of each segment.

    Args:
        input_trs: A :class:`TRSParser` instance for the input TRS file.
    """
    txt_dump, nb_la = "", 0
    txt_folder = os.path.join(input_trs.filepath, "txt")
    txt_input = os.path.join(txt_folder, f"{input_trs.filename}.txt")
    target_path = os.path.join(input_trs.filepath, "corrections", "la")
    os.makedirs(target_path, exist_ok=True)
    txt_output = os.path.join(target_path, f"{input_trs.filename}.txt")
    with open(txt_input, encoding="utf-8") as f:
        txt_input = f.read()
    txt_input = txt_input.split("\n")
    for line in txt_input:
        line_splitted = line.split(" ")
        if re.search("là", line_splitted[-1].lower()):
            nb_la += 1
            line_splitted[-1] = "la"
            line = " ".join(line_splitted)
        txt_dump += f"{line}\n"
    with open(txt_output, "w", encoding="utf-8") as f_txt:
        f_txt.write(txt_dump)
    print(f'\N{CHECK MARK} Corrected {nb_la} misplaced "là" in {input_trs.filename}')

    return


def correction_maj(input_trs: TRSParser):
    """Fix misplaced capital letters in the TRS file.

    Capitalizes words appearing directly after an NE ``<Event begin>`` tag,
    and lowercases all other non-XML transcription text.

    Args:
        input_trs: A :class:`TRSParser` instance for the input TRS file.
    """
    txt_dump, nb_maj = "", 0
    target_path = os.path.join(input_trs.filepath, "corrections", "maj")
    os.makedirs(target_path, exist_ok=True)
    trs_output = os.path.join(target_path, f"{input_trs.filename}.trs")
    with open(input_trs.input_trs, encoding="utf-8") as f:
        txt_input = f.read()
    txt_input = txt_input.split("\n")
    nb_l = len(txt_input)
    for line_id in range(nb_l):
        line = txt_input[line_id]
        if re.search("<.*>", line):
            pass
        else:
            is_entity = re.search('extent="begin" type="entities"', txt_input[line_id - 1])
            if is_entity:
                try:
                    line = line[0].upper() + line[1:]
                    nb_maj += 1
                except IndexError:
                    pass
            elif re.search("nontrans", line):
                pass
            else:
                try:
                    line = line[0].lower() + line[1:]
                    nb_maj += 1
                except IndexError:
                    pass
        txt_dump += f"{line}\n"
    with open(trs_output, "w", encoding="utf-8") as f_out:
        f_out.write(txt_dump)
    print(f"\N{CHECK MARK} Corrected {nb_maj} misplaced CAPITAL in {input_trs.filename}")

    return
