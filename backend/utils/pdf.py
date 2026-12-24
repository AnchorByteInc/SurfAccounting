"""A small, dependency-free PDF writer (M-07).

The application has to hand a customer a PDF and ships no PDF library. Adding
one would put a compiled dependency and its licence into an image that is
otherwise Flask and SQLAlchemy, for the sake of two pages of Helvetica text, so
the part of the format a printed document needs is written here instead:

* **Objects and the cross-reference table.** A PDF is a header, a tree of
  numbered objects and a table holding the byte offset of each one. Readers are
  forgiving about much of the format but not about a wrong offset, so the offsets
  are taken from the bytes actually written rather than assumed.
* **One page object and one content stream per page.** The content stream is
  PDF operators: `BT`/`ET` around a text object, `Tf` to select the font, `Td` to
  place it and `Tj` to show the string; `m`/`l`/`S` stroke a line.
* **The base-14 fonts.** `/Helvetica` and `/Helvetica-Bold` are present in every
  reader, so no font file has to be embedded — which is the other thing that
  would have needed a library.

Every layout in this application measures downwards from the top of the page, so
the conversion to PDF's bottom-left origin happens here, once, instead of in
every caller. Text is measured from the fonts' own width tables rather than
estimated, which is what makes a right-aligned column of figures line up and lets
a value that is too wide for its column be truncated where it is written instead
of by eye.

The output is reproducible: nothing in the file records when it was made, so the
same document produces the same bytes and a test can compare them.
"""

#: Page sizes in points (1/72 inch), the unit PDF measures in.
PAGE_SIZES = {
    'A4': (595.28, 841.89),
    'LETTER': (612.0, 792.0),
}

#: Width used for a character the tables below do not cover — an accented letter,
#: or the `?` an unencodable character is replaced with. It is the width of `?`,
#: which is what a truncated or mangled string mostly consists of.
DEFAULT_WIDTH = 556

# Helvetica's advance widths for the printable ASCII range, in 1/1000 of the font
# size, taken from the font's AFM metrics. Guessing them — an average per
# character — makes a right-aligned column visibly ragged, because "1" and "W"
# are not the same width.
_HELVETICA_WIDTHS = {
    ' ': 278, '!': 278, '"': 355, '#': 556, '$': 556, '%': 889, '&': 667,
    "'": 191, '(': 333, ')': 333, '*': 389, '+': 584, ',': 278, '-': 333,
    '.': 278, '/': 278,
    '0': 556, '1': 556, '2': 556, '3': 556, '4': 556, '5': 556, '6': 556,
    '7': 556, '8': 556, '9': 556,
    ':': 278, ';': 278, '<': 584, '=': 584, '>': 584, '?': 556, '@': 1015,
    'A': 667, 'B': 667, 'C': 722, 'D': 722, 'E': 667, 'F': 611, 'G': 778,
    'H': 722, 'I': 278, 'J': 500, 'K': 667, 'L': 556, 'M': 833, 'N': 722,
    'O': 778, 'P': 667, 'Q': 778, 'R': 722, 'S': 667, 'T': 611, 'U': 722,
    'V': 667, 'W': 944, 'X': 667, 'Y': 667, 'Z': 611,
    '[': 278, '\\': 278, ']': 278, '^': 469, '_': 556, '`': 333,
    'a': 556, 'b': 556, 'c': 500, 'd': 556, 'e': 556, 'f': 278, 'g': 556,
    'h': 556, 'i': 222, 'j': 222, 'k': 500, 'l': 222, 'm': 833, 'n': 556,
    'o': 556, 'p': 556, 'q': 556, 'r': 333, 's': 500, 't': 278, 'u': 556,
    'v': 500, 'w': 722, 'x': 500, 'y': 500, 'z': 500,
    '{': 334, '|': 260, '}': 334, '~': 584,
}

_HELVETICA_BOLD_WIDTHS = {
    ' ': 278, '!': 333, '"': 474, '#': 556, '$': 556, '%': 889, '&': 722,
    "'": 238, '(': 333, ')': 333, '*': 389, '+': 584, ',': 278, '-': 333,
    '.': 278, '/': 278,
    '0': 556, '1': 556, '2': 556, '3': 556, '4': 556, '5': 556, '6': 556,
    '7': 556, '8': 556, '9': 556,
    ':': 333, ';': 333, '<': 584, '=': 584, '>': 584, '?': 611, '@': 975,
    'A': 722, 'B': 722, 'C': 722, 'D': 722, 'E': 667, 'F': 611, 'G': 778,
    'H': 722, 'I': 278, 'J': 556, 'K': 722, 'L': 611, 'M': 833, 'N': 722,
    'O': 778, 'P': 667, 'Q': 778, 'R': 722, 'S': 667, 'T': 611, 'U': 722,
    'V': 667, 'W': 944, 'X': 667, 'Y': 667, 'Z': 611,
    '[': 333, '\\': 278, ']': 333, '^': 584, '_': 556, '`': 333,
    'a': 556, 'b': 611, 'c': 556, 'd': 611, 'e': 556, 'f': 333, 'g': 611,
    'h': 611, 'i': 278, 'j': 278, 'k': 556, 'l': 278, 'm': 889, 'n': 611,
    'o': 611, 'p': 611, 'q': 611, 'r': 389, 's': 556, 't': 333, 'u': 611,
    'v': 556, 'w': 778, 'x': 556, 'y': 556, 'z': 500,
    '{': 389, '|': 280, '}': 389, '~': 584,
}


def string_width(text, size=10, bold=False):
    """How wide `text` is when set in Helvetica at `size` points, in points."""
    widths = _HELVETICA_BOLD_WIDTHS if bold else _HELVETICA_WIDTHS
    units = sum(widths.get(character, DEFAULT_WIDTH) for character in str(text))
    return units * size / 1000.0


def _number(value):
    """A coordinate as PDF writes it: at most four decimals, no trailing zeros."""
    text = f'{float(value):.4f}'.rstrip('0').rstrip('.')
    return '0' if text in ('', '-0') else text


def _encode(value):
    """`value` as the bytes a WinAnsi literal string may contain.

    A character the encoding cannot represent becomes `?`, so an em dash or an
    emoji in a customer's name cannot produce a file no reader will open.
    Control characters become spaces for the same reason: a raw newline inside a
    literal string is legal but shows up as nothing at all.
    """
    text = ''.join(' ' if character < ' ' or character == '\x7f' else character
                   for character in str(value))
    return text.encode('cp1252', 'replace')


def _escape(data):
    """Escape the three characters that mean something inside a PDF string."""
    return data.replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)')


def _truncate(text, width, size, bold):
    """`text`, cut to `width` points and marked with an ellipsis when it had to be.

    Three dots rather than U+2026, so the ellipsis has a measured width like every
    other character in the string.
    """
    if width is None or string_width(text, size, bold) <= width:
        return text

    ellipsis = '...'
    available = width - string_width(ellipsis, size, bold)
    if available <= 0:
        return ''

    kept = ''
    for character in text:
        if string_width(kept + character, size, bold) > available:
            break
        kept += character
    return kept + ellipsis


def _font_object(name):
    """The dictionary for one of the base-14 fonts, in WinAnsi."""
    return (
        f'<< /Type /Font /Subtype /Type1 /BaseFont /{name} '
        '/Encoding /WinAnsiEncoding >>'
    ).encode('ascii')


class PdfDocument:
    """One PDF file, built a page at a time.

    `title` goes into the file's information dictionary, which is what a reader
    shows in its window title and what a print dialog offers as the job name.

    Coordinates are measured from the top-left corner of the page, with y growing
    downwards, because that is how the layouts that use this class are written.
    """

    def __init__(self, title='', size='A4'):
        size = str(size).upper()
        if size not in PAGE_SIZES:
            raise ValueError(
                f"Unknown page size {size!r}. Expected one of: {', '.join(PAGE_SIZES)}."
            )

        self.title = title or ''
        self.width, self.height = PAGE_SIZES[size]
        self._pages = []
        self._current = -1
        self.add_page()

    @property
    def page_count(self):
        """How many pages the document has so far."""
        return len(self._pages)

    def add_page(self):
        """Start a new, empty page and make it the one that is drawn on."""
        self._pages.append([])
        self._current = len(self._pages) - 1
        return self._current

    def add_footer(self, draw):
        """Call `draw(document, page_number, page_count)` for every page.

        A footer reads "Page 2 of 3", and the total is only known once the last
        page has been laid out. The footers are therefore the one thing drawn
        after the content rather than while it is being written.
        """
        total = len(self._pages)
        current = self._current
        try:
            for index in range(total):
                self._current = index
                draw(self, index + 1, total)
        finally:
            self._current = current

    def text(self, x, y, value, size=10, bold=False, align='left', width=None):
        """Write `value` with its baseline `y` points below the top of the page.

        `align` places the string relative to `x`: a right-aligned column puts the
        *end* of the text on `x`, which is what makes a column of figures line up.
        `width` truncates the text with an ellipsis when it does not fit, so a long
        description cannot run into the column beside it.
        """
        text = _truncate('' if value is None else str(value), width, size, bold)
        if not text:
            return

        if align == 'right':
            x -= string_width(text, size, bold)
        elif align == 'center':
            x -= string_width(text, size, bold) / 2

        stream = (
            f"BT /{'F2' if bold else 'F1'} {_number(size)} Tf "
            f"{_number(x)} {_number(self.height - y)} Td "
        ).encode('ascii')
        stream += b'(' + _escape(_encode(text)) + b') Tj ET'
        self._page().append(stream)

    def line(self, x1, y1, x2, y2, width=0.5, gray=0.7):
        """Stroke a line between two points, measured from the top left."""
        stream = (
            f"{_number(gray)} {_number(gray)} {_number(gray)} RG "
            f"{_number(width)} w "
            f"{_number(x1)} {_number(self.height - y1)} m "
            f"{_number(x2)} {_number(self.height - y2)} l S"
        ).encode('ascii')
        self._page().append(stream)

    def to_bytes(self):
        """The whole file, with a cross-reference table pointing at real offsets."""
        objects = self._objects()

        out = bytearray(b'%PDF-1.4\n')
        # A file whose first bytes are text is treated as text by the tools that
        # sniff content types, so this comment — the one the format's own
        # examples carry — marks the file as binary.
        out += b'%\xe2\xe3\xcf\xd3\n'

        offsets = []
        for body in objects:
            offsets.append(len(out))
            out += f'{len(offsets)} 0 obj\n'.encode('ascii')
            out += body
            out += b'\nendobj\n'

        # Every entry of the table is exactly 20 bytes: a 10 digit offset, a
        # space, a 5 digit generation, a space, the in-use marker and two bytes
        # of end of line. A reader seeks by multiplying, so the width is not
        # cosmetic.
        xref_offset = len(out)
        out += f'xref\n0 {len(objects) + 1}\n'.encode('ascii')
        out += b'0000000000 65535 f \n'
        for offset in offsets:
            out += f'{offset:010d} 00000 n \n'.encode('ascii')

        out += (
            f'trailer\n'
            f'<< /Size {len(objects) + 1} /Root 1 0 R /Info 5 0 R >>\n'
            f'startxref\n{xref_offset}\n'
        ).encode('ascii')
        out += b'%%EOF'
        return bytes(out)

    def _page(self):
        """The command list of the page currently being drawn on."""
        if self._current < 0:  # pragma: no cover - __init__ always adds a page
            self.add_page()
        return self._pages[self._current]

    def _info_object(self):
        """The information dictionary: the title, and nothing that varies."""
        title = _escape(_encode(self.title))
        return b'<< /Title (' + title + b') /Producer (Surf Accounting) >>'

    def _objects(self):
        """The body of every object, in object-number order.

        The numbering is fixed so a page's content stream can be referred to
        before it is built: 1 the catalog, 2 the page tree, 3 and 4 the two fonts,
        5 the information dictionary, and then a page object and its content
        stream for each page.
        """
        page_ids = []
        content_ids = []
        next_id = 6
        for _page in self._pages:
            page_ids.append(next_id)
            content_ids.append(next_id + 1)
            next_id += 2

        kids = ' '.join(f'{page_id} 0 R' for page_id in page_ids)
        media_box = f'[0 0 {_number(self.width)} {_number(self.height)}]'
        resources = '<< /Font << /F1 3 0 R /F2 4 0 R >> >>'

        objects = [
            b'<< /Type /Catalog /Pages 2 0 R >>',
            f'<< /Type /Pages /Kids [{kids}] /Count {len(self._pages)} >>'.encode('ascii'),
            _font_object('Helvetica'),
            _font_object('Helvetica-Bold'),
            self._info_object(),
        ]

        for content_id, commands in zip(content_ids, self._pages, strict=True):
            stream = b'\n'.join(commands)
            objects.append(
                f'<< /Type /Page /Parent 2 0 R /MediaBox {media_box} '
                f'/Resources {resources} /Contents {content_id} 0 R >>'.encode('ascii')
            )
            objects.append(
                f'<< /Length {len(stream)} >>\nstream\n'.encode('ascii')
                + stream
                + b'\nendstream'
            )

        return objects
