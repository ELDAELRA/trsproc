# README

![GitHub Tag](https://img.shields.io/github/v/tag/ELDAELRA/trsproc)

*trsproc* is a Python module allowing multiple operations and automatic processing of TRS files from [Transcriber](https://sourceforge.net/projects/trans/ "Download link").

Prior installation of Python 3.6+ is necessary. Install *trsproc* using pip and fork it on GitHub.

```
pip install trsproc
```

## USAGE FROM THE COMMAND LINE

*trsproc* may be called directly from the Terminal and it will perform the specified flag on the current directory by default.

### OPTIONAL ARGUMENTS

Some optional arguments are available for advanced processing.

```
trsproc flag [-option [option_argument_if_needed]]
```

**NB** `-h` produces a help summary including the possible arguments and the links to the documentation.

* `-a` or `--audio` followed by the audio format used for the audio data corresponding to the input TRS if it is different from WAV.

* `-cl` or `--correctionlevel` followed by the number corresponding to the correction applied to the original text according to the ELDA's interlnal script lexicalproc:
  * 0, no corrections;
  * 1, custom spelling corrections (_csp);
  * 2, automatic spelling corrections (_sp);
  * 3, automatic grammatical corrections (_gram);
  * 12, custom and automatic spelling corrections (_csp_sp) ;
  * 13, custom spelling and grammatical corrections (_csp_gram);
  * 23, automatic spelling and grammatical corrections (_sp_gram);
  * 123, custom spelling, automatic one and grammatical corrections (_csp_sp_gram).

* `-f` or `--folder` followed by a path allows to target the specified directory instead of the current one.

* `-jkz` or `--japkorzh` must be specified if the language to be processed in the input TRS does not use ASCII/Latin based characters.

* `-plh` or `--placeholder` must be specified if the processing of the `txt` flag must only produce txt files.

* `-punct` or `--punctuation` may be used in order to clear all punctuation from in the resulting txt files. The punctiation list is available at `parser.replace_punctuations(sentence)`.

* `-s` or `--section` followed by the alternative target section name if the processing of the `rpt` or `tmp` flag must target a section other than the default one, i.e. "report".

* `-t` or `--tag` followed by the alternative language to be added during the processing of the `lang` flag.

### FLAGS

In case of incorrect flag the list of possible ones and their function will be printed in the console. The same list will also appear if no flag is provided.

* `cne` deletes the Named Entity annotations if any are present in the input TRS.

* `crt` applies specific corrections according to the function chosen from the prompted list.
  * `turn_difference_trs` search for differences in segmentation for the input TRS and its twin placed in a subfolder named "twin";
  * `trs_empty_space_before_ne` adds an empty space before each NE annotation and save the new TRS in a separate subfolder;
  * `correction_la` corrects sentences ending with là in la in the input txt. This needs the execution of `txt` flag beforehand;
  * `correction_maj` corrects misplaced capiral letters.

* `ne` extracts the Named Entity annotations if any are present in the input TRS and put them in a tabular file.

* `lang` adds a language tag to each transcription segment not having one in the input TRS. It also modifies the actual language tags using the provided language dictionary in JSON format named "lang-tag.json" in the same input folder.

* `pne` pre-annotates the input TRS using the table created in the `ne` flag as a custom annotation dictionnary.

* `prt` print the parsed TRS contents directly in the console.

* `rpt` performs the operations of the `tmp` and `vsi` flags in order to obtain the basic elements for data validation. An additional report is produced with pause segments longer than 0.5s and speech segments shorter than 10s.

* `rs` calculates the minimum sample needed for the validation of the input TRS transcription and the extracts random segments (audio and text, the latter in a tabular file) according to a given quantity.

* `rsne` calculates the minimum sample needed for the validation of Named Entities of the input TRS and extracts them (audio segments and text, the latter in a tabular file) randomly by a given amount.

* `tg` converts TRS files to TextGrid files and TextGrid files back to TRS files, following the extension of each file. See [TextGrid conversion](#textgrid-conversion-tg) for the layout of the TextGrids and the options.

* `tmp` creates TRS-temporary files in a directory named "tmp". By default, these files contain only the "report" section(s) of the original TRS.

* `trs` rewrites a TRS file using the input txt file and a TRS-placeholder placed in a subfolder of the parent input folder. The rewritten TRS will have the content of the txt and the structure of the TRS-placeholder.

* `tsv` produces a tabular file from with the structures and contents of the TRS files.

* `txt` creates txt and TRS-placeholder files. The first only containing the transcription of the original TRS, the latter having its XML structure.

* `vad` converts TextGrid files resulting from the use of a voice activity detection algorithm (VAD) into TRS files.

* `vsi-lang` produces a tabular file containing basic information abouth the language tags present in the input TRS.

* `vsi` produces a tabular file containing basic lexical information and statistics concerning the input TRS.

### TextGrid conversion (`tg`)

```bash
trsproc tg                      # current directory
trsproc tg path/to/folder       # a folder
trsproc tg --file sample.trs    # a single file
trsproc tg --inline xml         # TRS markup in the TextGrids
```

`tg` collects the `.trs` and `.TextGrid` files of the folder (whatever the case of the extension) and converts each one next to itself: `sample.trs` gives `sample.TextGrid`, and `sample.TextGrid` gives `sample.trs`.

**When a folder holds both `sample.trs` and `sample.TextGrid`, each one is converted over the other.** The file modified last is converted first, so that its content is the one kept. To convert in one direction only, use `--file`.

A file that cannot be converted is reported with a `⚠` line and skipped; the other files are still converted, and the exit code is non-zero.

#### Layout of the TextGrids

The conversion is lossless: every piece of information in the TRS file has one place in the TextGrid, so that converting back gives an equivalent TRS file. The TextGrid holds seven tiers:

| Tier | Role | Content of an interval |
| --- | --- | --- |
| `transcription` | to edit | the text, with the inline elements written inline |
| `TRS-turn` | to edit | the TRS turns: speaker ids, then `mode`, `fidelity`, `channel` |
| `TRS-section` | to edit | the TRS sections: `type`, then the topic ids |
| `TRS-meta` | file declarations | one interval: `Trans`, `Episode`, each `Speaker` and `Topic` |
| `speaker` | read only | names of the speakers of the turn |
| `sex` | read only | types of the speakers of the turn |
| `NE` | read only | named entities of the segment, as `class:content_` |

Edit the `transcription`, `TRS-turn` and `TRS-section` tiers only. The `speaker`, `sex` and `NE` tiers are computed from them: a difference is an error, and clearing or deleting one of these tiers turns its check off. Times are read in the `transcription` tier only through the start of each interval, which must fall inside a `TRS-turn` interval, itself inside a labelled `TRS-section` interval.

#### Inline elements

`--inline` chooses how the inline elements are written in the `transcription` tier. The mode is recorded in `TRS-meta` and used to read the file back.

| Element | `markers` (default) | `xml` |
| --- | --- | --- |
| noise / pronunciation event | `[nontrans]`, `[pronpi]` | `<Event desc="nontrans" type="noise" extent="instantaneous"/>` |
| language span | `[lang=en-] … [-lang=en]` | `<Event desc="en" type="language" extent="begin"/> … <Event desc="en" type="language" extent="end"/>` |
| entity span | `[ent=loc-] Lyon [-ent=loc]` | `<Event desc="loc" type="entities" extent="begin"/> Lyon <Event desc="loc" type="entities" extent="end"/>` |
| other event, comment, background, vocal | `[Comment desc=laughs]` | `<Comment desc="laughs"/>` |
| speaker change inside a turn | `[Who nb=1]` | `<Who nb="1"/>` |

In `markers` mode, a literal bracket of the transcription is doubled: `[[nontrans]]` is the word `[nontrans]`, while `[nontrans]` is a noise event.

#### TextGrids without `TRS-meta`

A TextGrid without a `TRS-meta` tier is read in the former layout of `tg` (`transcription`, with optional `speaker`, `sex` and `NE` tiers). That layout cannot hold everything: each interval becomes a turn of its own inside a single `report` section, and the topics, the turn attributes and the file declarations are replaced by defaults. Such TextGrids are read, never written.

#### Limits

* A TRS file whose turns overlap in time cannot be converted: the `TRS-turn` tier cannot hold overlapping intervals. The error names the interval.
* A section without any turn, and a turn without any text, are dropped with a warning when the TextGrid is converted back to a TRS file.

## IMPORTING AS A MODULE

The class *TRSParser* may be imported in Python for scripting pusposes using `from trsproc.parser import TRSParser`. It may be used to convert a TRS file into a Python TRSParser object. 

### TRSParser class

When the class is initiated only the TRS file path must be provided. parameters `audio_format` and `lang` may be modified from their default values if needed. `audio_format` defaults to `'wav'` and is used to find an audio file with the same name and location of the TRS. `lang` defaults to `'eu'` and is used This is mainly used for word count in the transcription and can be changed to `'jkz'` in order to process a character count instead based on UNICODE characters.  

#### Attributes

* `tree` is the parsed XML tree.

* `root` is the root of the parsed XML tree.

* `input_trs` is the complete path to the parsed TRS file.

* `filepath` is the path to the folder of the parsed TRS file.

* `corpus` is the name of the folder where the TRS file is located.

* `filename` is the name of the parsed TRS file.

* `lang` refers to the lang parameter from the TRSParser call.

* `section_duration` represents the sum of the duration of all the sections present in the TRS file. Returns 'Section not found' value if there is no section tag in the TRS file.

* `fileduration` represents the duration of an audio file having the same name and location of the TRS. Returns 'audio not found' value if it fails to find an audio file.

* `speakers` is a Python dictionary containing the speakers' information provided in the TRS header if any. The speaker's id is used as key, the value is a tuple of speaker's name and sex.
        
* `contents` is a Python dictionary containing all the information about the TRS' segments and the overall transcription.
  * `contents[n]` represents a segment where n is its rank in the transcription. Each segment has seven keys:
    * `contents[n]['xmin']` is the segment starting point in seconds.
    * `contents[n]['xmax']` is the segment ending point in seconds.
    * `contents[n]['duration']` is the segment duration in seconds.
    * `contents[n]['tokens']` is the number of tokens present in the segment.
    * `contents[n]['content']` is the segment transcription.
    * `contents[n]['speaker']` is the segment speaker if any.
    * `contents[n]['SNR']` is the Signal-to-noise ratio of the segment. It returns `'NA'` if the SNR computation fails.
  * `contents['NE']` is a dictionary of all the Named Entities present in the TRS if any.  
    * `contents['NE'][n]` represents a Named Entity entry where n is its rank in the transcription. Each NE has four keys:
    * `contents['NE'][n]['class']` is the Named Entity class.
    * `contents['NE'][n]['xmin']` is the Named Entity starting point in seconds.
    * `contents['NE'][n]['segmentID']` is the id of the segment where the Named Entity has been annotated.
    * `contents['NE'][n]['content']` is the transcription associated with the Named Entity.

  * `contents[0]` contains overall statistics about the TRS file.
    * `contents[0]['totalSegments']` returns the total number of segments in the TRS.
    * `contents[0]['totalWords']` returns the total number of word (separated by a white space in case of `lang='eu'`. It returns the total number of UNICODE characters in case of `lang='jkz'`
    * `contents[0]['totalNE']` returns the total number of Named Entities in the TRS if any.
    * `contents[0]['totalNonTrans']` returns the total number of nontrans tags in the TRS if any.
    * `contents[0]['totalPronPi']` returns the total number of pi tags in the TRS if any.
    * `contents[0]['totalTrans']` returns the total number of segments having an actual transcription.
    * `contents[0]['totalLang']` returns the total number of language tags in the TRS if any.
    * `contents[0]['otherLang']` contains a list of the different languages annotated in the TRS.
    * `contents[0]['duration']` returns the total duration of the segments having transcription, pi and nontrans annotations.
    * `contents[0]['durationTrans']` returns the duration of the transcribed segments.
    * `contents[0]['durationNonTrans']` returns the duration of the nontrans segments.
    * `contents[0]['meanSNR']` returns the mean SNR of the audio file or `'NA'` if it fails to compute it.
    
#### Functions

* `retrieve_contents(self)` is a basic function used to retrieve all the contents information from the input TRS file into a dictionnary structure.

* `print(self)` prints the TRS contents in the console.

* `summary_lang_trs(self)` creates a tsv file containing the information about the languages spoken in the TRS.
 
* `trs_to_txt(self, need_placeholder=True)` creates a txt file and a TRS-placeholder from the input TRS.
 
* `txt_to_trs(input_txt, from_correction=0)` creates a TRS file from the content of a txt file and the structure of a TRS-placeholder one.
 
* `clean_ne_from_trs(self)` creates a new TRS file without the Named Entity annotations of the origin one.
 
* `validate_trs(self)` creates a tsv file with the contents information and statistics from the input TRS.
 
* `trs_to_tsv(self)` transforms the input TRS structure and content into a tsv file.
 
* `vad_to_trs(input_tg)` creates a TRS file following the structure of the input TextGrid file having only one Tier called "VAD".
 
* `trs_to_textgrid(self, tiers_list=["transcription", "speaker", "sex", "NE"])` creates a TextGrid file based on the segmentation and content of the input TRS, in the former four tier layout. The `tg` flag does not use it anymore: see [TextGrid conversion](#textgrid-conversion-tg).
 
* `textgrid_to_trs(input_tg)` creates a TRS file following the structure of the input TextGrid, in the former four tier layout. The `tg` flag does not use it anymore: see [TextGrid conversion](#textgrid-conversion-tg).
 
* `retrieve_ne_to_tsv(self)` retrieves all the Named Entity annotations from the input TRS and wrties them in a tsv file.
 
* `trs_tmp(self, section_type="report")` creates a partial TRS file retaining only the target section content.

### Other functions

TextGrid conversion, as used by the `tg` flag:

* `parse_textgrid_file(file_path)` reads a Praat TextGrid file (long format, UTF-8 or UTF-16) into a `TextGrid` model. Invalid content raises `TextGridParseError` with the offending line.

* `write_textgrid(textgrid, file_path)` writes a `TextGrid` model as a Praat TextGrid file. Two writings of the same model give the same bytes.

* `transcription_to_textgrid(transcription, inline="markers")` builds the lossless `TextGrid` of a `Transcription`.

* `textgrid_to_transcription(textgrid, file_path)` builds the `Transcription` of a `TextGrid`, in the lossless layout or in the former four tier layout. A layout that is incomplete or inconsistent raises `ConversionError`.

* `parser.replace_punctuations(sentence)` deletes the punctuations in the following list from the input: `["\ufeff", "\u00A0", "\u2019", ".", ":", ";", "!", '"', "/", "\\", "%", "'"]`
 
* `parser.praat_snr_for_segment(audio, seg_start, seg_end)` computes Signal-to-Noise ratio using Praat parselmouth formula on the selected start and end frames of the input audio signal.
 
* `utils.parse_json(json_input)` returns a Python dictionary from the input json file.

* `utils.tmp_report(trs_input, section_type="report")` creates a tsv file containing the statistical information of the input TRS and the target section validation report with segments < 10s and pauses > 0.5s.

* `utils.sample_from_dict(input_dict, sample)` returns random keys from the input dictionary.
 
* `utils.random_sampling(list_trs, save_path)` asks user for population size input and returns the minimum sample size, a tsv file table with random sampled segments from the population and audio segment files.
 
* `utils.random_sampling_ne(list_trs, save_path)` asks user for population size input and returns the minimum sample size, a table with random sampled named entities from the population and audio segments files.
 
* `utils.create_update_dict_ne(table_info, ne_dict, ne_origin)` creates or updates the table with extracted Named Entities from TRS annotations.
 
* `utils.trs_preannotation(input_trs: TRSParser)` creates a new TRS pre-annotated using the previously created Named Entities table.
 
* `utils.pre_annotate_ne_len1(input_trs: TRSParser, dict_ne)` pre-annotates the input TRS with Named Entoties of length 1.
 
* `utils.pre_annotate_ne_len_plus(input_file, list_ne, dict_ne)` pre-annotates the input TRS with Named Entoties of length higher than 1.
 
The following functions are used in case of custom corrections:

* `utils.turn_difference_trs(input_trs: TRSParser)` returns the list in segmetnation between the input TRS and its twin.
 
* `utils.trs_empty_space_before_ne(input_trs: TRSParser)` creates a new TRS with an empty space before each Named Entity annotation.
 
* `utils.correction_la(input_trs: TRSParser)` creates a new txt correcting 'là' to 'la' and the end of its sentences.
 
* `utils.correction_maj(input_trs: TRSParser)` creates a new TRS with the corrected misplaced capital letters from the input one.
 
