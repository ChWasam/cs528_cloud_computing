import argparse
import logging
import re
from collections import Counter

import apache_beam as beam
from apache_beam.io import fileio
from apache_beam.options.pipeline_options import PipelineOptions, SetupOptions

TAG_RE = re.compile(r"<[^>]+>")
WORD_RE = re.compile(r"[a-zA-Z']+")
TOP_N = 5


def file_to_trigram_counts(readable_file):

    text = readable_file.read_utf8()
    text = TAG_RE.sub(" ", text)
    words = WORD_RE.findall(text.lower())
    counts = Counter(
        (words[i], words[i + 1], words[i + 2]) for i in range(len(words) - 2)
    )
    yield from counts.items()


def format_top(ranked):
    lines = [f"Top {TOP_N} word trigrams:"]
    for rank, (trigram, count) in enumerate(ranked, start=1):
        lines.append(f"  {rank}. \"{' '.join(trigram)}\": {count}")
    return lines


def run(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="GCS/local glob for the HTML files")
    parser.add_argument("--output", required=True, help="Output path prefix for the report")
    known_args, pipeline_args = parser.parse_known_args(argv)

    pipeline_options = PipelineOptions(pipeline_args)
    pipeline_options.view_as(SetupOptions).save_main_session = True

    with beam.Pipeline(options=pipeline_options) as p:
        top_trigrams = (
            p
            | "MatchFiles" >> fileio.MatchFiles(known_args.input)
            | "ReadMatches" >> fileio.ReadMatches()
            | "Reshuffle" >> beam.Reshuffle()
            | "ExtractTrigramCounts" >> beam.FlatMap(file_to_trigram_counts)
            | "SumTrigram" >> beam.CombinePerKey(sum)
            | "TopTrigrams" >> beam.combiners.Top.Of(TOP_N, key=lambda kv: kv[1])
        )

        (
            top_trigrams
            | "FormatReport" >> beam.FlatMap(format_top)
            | "Write" >> beam.io.WriteToText(known_args.output, shard_name_template="")
        )


if __name__ == "__main__":
    logging.getLogger().setLevel(logging.INFO)
    run()
