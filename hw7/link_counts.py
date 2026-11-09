import argparse
import logging
import os
import re

import apache_beam as beam
from apache_beam.options.pipeline_options import PipelineOptions, SetupOptions

HREF_RE = re.compile(r'href\s*=\s*"([^"]+)"', re.IGNORECASE)
TOP_N = 5


def extract_links(record):
    file_path, line = record
    source = os.path.basename(file_path)
    for target in HREF_RE.findall(line):
        yield (source, os.path.basename(target))


def format_top(label, ranked):
    lines = [f"Top {TOP_N} files by {label}:"]
    for rank, (name, count) in enumerate(ranked, start=1):
        lines.append(f"  {rank}. {name}: {count}")
    return lines


def run(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="GCS/local glob for the HTML files")
    parser.add_argument("--output", required=True, help="Output path prefix for the report")
    known_args, pipeline_args = parser.parse_known_args(argv)

    pipeline_options = PipelineOptions(pipeline_args)
    pipeline_options.view_as(SetupOptions).save_main_session = True

    with beam.Pipeline(options=pipeline_options) as p:
        links = (
            p
            | "Read" >> beam.io.ReadFromTextWithFilename(known_args.input)
            | "ExtractLinks" >> beam.FlatMap(extract_links)
        )

        outgoing_top = (
            links
            | "KeySource" >> beam.Map(lambda kv: (kv[0], 1))
            | "SumOutgoing" >> beam.CombinePerKey(sum)
            | "TopOutgoing" >> beam.combiners.Top.Of(TOP_N, key=lambda kv: kv[1])
        )

        incoming_top = (
            links
            | "KeyTarget" >> beam.Map(lambda kv: (kv[1], 1))
            | "SumIncoming" >> beam.CombinePerKey(sum)
            | "TopIncoming" >> beam.combiners.Top.Of(TOP_N, key=lambda kv: kv[1])
        )

        def build_report(_, incoming_ranked, outgoing_ranked):
            return (
                format_top("incoming links", incoming_ranked)
                + [""]
                + format_top("outgoing links", outgoing_ranked)
            )

        (
            p
            | "Seed" >> beam.Create([None])
            | "BuildReport"
            >> beam.FlatMap(
                build_report,
                incoming_ranked=beam.pvalue.AsSingleton(incoming_top),
                outgoing_ranked=beam.pvalue.AsSingleton(outgoing_top),
            )
            | "Write" >> beam.io.WriteToText(known_args.output, shard_name_template="")
        )


if __name__ == "__main__":
    logging.getLogger().setLevel(logging.INFO)
    run()
