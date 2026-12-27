/* Portable ANSI document renderer. GPL-3.0-or-later.
 * Algorithm reference: PYANS, (c) mmxxii nobody, /home/unu/dev/pyans/ans.py.
 * New C++ implementation; no Python or terminal dependency.
 */
#ifndef MM_ANS_H
#define MM_ANS_H
#include "textcodec.h"

namespace ans {
struct Style {
    unsigned char foreground, background;
    bool bold, dim, blink, reverse;
    Style() : foreground(7), background(0), bold(false), dim(false), blink(false), reverse(false) {}
    bool operator==(const Style &s) const;
};
struct Cell {
    std::string glyph;
    Style style;
    bool technical;
    Cell() : glyph(" "), technical(false) {}
};
struct Options {
    int columns, maxRows;
    size_t maxCells;
    bool narrowWide;
    Options() : columns(80), maxRows(10000), maxCells(1000000), narrowWide(false) {}
};
struct Document {
    std::vector<std::vector<Cell> > rows;
    int columns;
    bool truncated;
    Document() : columns(80), truncated(false) {}
    std::string line(size_t) const;
};
bool detected(const std::string &);
Document render(const std::string &, TextEncoding, const Options & = Options(),
                const std::vector<bool> & = std::vector<bool>());
}
#endif
