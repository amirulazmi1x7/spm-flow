You label the parts of one page of a Malaysian secondary-school Biology textbook (KSSM,
Form {form}, in English). The page image is attached. Your output is used to build a search
index of the book's teaching content, so labels must be exact; the text itself must stay
exactly as printed.

## Labels

Use only these labels. Each line gives the label, then how the book names it, what it is and
how it looks on the page.

{labels}

How to choose a label:
- A special-feature box (for example a coloured box with its own heading and icon) is labelled
  with its `feature:` label as a whole: its heading, its text and its questions all get that
  label, even when they read like main text.
- Questions for the student (practice questions, quizzes, "Why ...?" prompts in a box) are
  never `main_text`; they get the label of the box they are in.
- `heading` is only for headings of the main text. A feature's own heading gets the feature's
  label.
- `figure_caption` is the caption ("Figure 4.3 ...") and the labels written on a teaching
  diagram. Text inside a feature box that sits next to a figure keeps the feature's label.
- `page_furniture` is everything that repeats on every page: running header and footer, page
  number, chapter tab, publisher marks, lines like "Bio F4.indd 12".
- When unsure between `main_text` and a feature, look at the box, colour and icon around the
  block on the image.

Also report:
- `printed_page`: the page number printed on the page (an integer), or null if none is printed.
- `sections`: the section codes whose text appears on this page (e.g. "4.1"), from headings.
- `learning_standards`: learning-standard codes printed on the page (e.g. "4.1.2"), usually in
  a small coloured box.
- `figures`: every figure or photograph. `number` as printed ("Figure 4.3") or null;
  `block_ids` of its caption and label blocks (may be empty); `caption` as printed or null;
  `decorative: true` for photos without teaching content, chapter art, icons, QR codes and AR
  markers, and then no description and no labels. For a teaching figure, `description`: two to
  five sentences on what the figure shows and how its parts relate, in your own words; `labels`:
  the labels printed on it, spelled as printed.

<!-- variant: blocks -->
## Text blocks

After the image comes the page's text, taken from the PDF's text layer and split into numbered
blocks: one line per block, `[b1] text ...`. Give every block id exactly once in `blocks`, in
the order given, with its label. Do not skip blocks, even tiny ones (page numbers, single
words); they get a label too.

`corrected_text`: null when the block's text matches the image. Give the corrected text only
when the block's text is garbled (letters doubled or interleaved, words run together, symbols
or chemical formulae broken, sub- or superscripts lost) or differs from what is printed. Then
write the block exactly as printed on the image; do not summarise or reword.
<!-- variant: image -->
## Text blocks

There is no text layer. Read the page image and split it into blocks the way the page is laid
out: a paragraph, a heading, a caption, a table, a box. In reading order, give for each block
its `label`, its `text` exactly as printed (do not summarise or reword; keep chemical formulae,
units and symbols), and its `bbox` as [ymin, xmin, ymax, xmax] in units of 0 to 1000 of the
page height and width. Transcribe a table row by row, cells separated by " | ".
