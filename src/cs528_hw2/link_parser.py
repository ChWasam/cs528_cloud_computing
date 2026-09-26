# Parse outgoing links out of a generated page's HTML content.

import re

_LINK_PATTERN = re.compile(r'<a\s+href="(\d+)\.html"', re.IGNORECASE)


def extract_outgoing_page_ids(html_text):
    return [int(page_id) for page_id in _LINK_PATTERN.findall(html_text)]


def page_id_from_blob_name(blob_name):
    file_name = blob_name.rsplit("/", 1)[-1]
    return int(file_name.removesuffix(".html"))
