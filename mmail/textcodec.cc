/* MultiMail Unicode support. Distributed under GPL version 3 or later. */
#include "textcodec.h"
#include <ctype.h>
#include <limits.h>
#include <stdlib.h>
#include <stdio.h>
#include <wchar.h>

namespace textcodec {
static const unsigned short cp437[128] = {
0x00c7,0x00fc,0x00e9,0x00e2,0x00e4,0x00e0,0x00e5,0x00e7,
0x00ea,0x00eb,0x00e8,0x00ef,0x00ee,0x00ec,0x00c4,0x00c5,
0x00c9,0x00e6,0x00c6,0x00f4,0x00f6,0x00f2,0x00fb,0x00f9,
0x00ff,0x00d6,0x00dc,0x00a2,0x00a3,0x00a5,0x20a7,0x0192,
0x00e1,0x00ed,0x00f3,0x00fa,0x00f1,0x00d1,0x00aa,0x00ba,
0x00bf,0x2310,0x00ac,0x00bd,0x00bc,0x00a1,0x00ab,0x00bb,
0x2591,0x2592,0x2593,0x2502,0x2524,0x2561,0x2562,0x2556,
0x2555,0x2563,0x2551,0x2557,0x255d,0x255c,0x255b,0x2510,
0x2514,0x2534,0x252c,0x251c,0x2500,0x253c,0x255e,0x255f,
0x255a,0x2554,0x2569,0x2566,0x2560,0x2550,0x256c,0x2567,
0x2568,0x2564,0x2565,0x2559,0x2558,0x2552,0x2553,0x256b,
0x256a,0x2518,0x250c,0x2588,0x2584,0x258c,0x2590,0x2580,
0x03b1,0x00df,0x0393,0x03c0,0x03a3,0x03c3,0x00b5,0x03c4,
0x03a6,0x0398,0x03a9,0x03b4,0x221e,0x03c6,0x03b5,0x2229,
0x2261,0x00b1,0x2265,0x2264,0x2320,0x2321,0x00f7,0x2248,
0x00b0,0x2219,0x00b7,0x221a,0x207f,0x00b2,0x25a0,0x00a0};

unsigned long next(const std::string &s, size_t &pos, bool *ok)
{
    if (ok) *ok = true;
    if (pos >= s.size()) return 0;
    size_t start = pos;
    unsigned char c = s[pos++];
    if (c < 128) return c;
    int count = c >= 0xc2 && c <= 0xdf ? 1 : c >= 0xe0 && c <= 0xef ? 2 : c >= 0xf0 && c <= 0xf4 ? 3 : -1;
    unsigned long value = count == 1 ? c & 31 : count == 2 ? c & 15 : c & 7;
    if (count >= 0 && pos + count <= s.size()) {
        bool good = true;
        for (int i = 0; i < count; i++) {
            unsigned char part = s[pos + i];
            if ((part & 0xc0) != 0x80) good = false;
            value = (value << 6) | (part & 63);
        }
        if (good && value >= (count == 1 ? 0x80UL : count == 2 ? 0x800UL : 0x10000UL)
                && value <= 0x10ffff && !(value >= 0xd800 && value <= 0xdfff)) {
            pos += count;
            return value;
        }
    }
    pos = start + 1;
    if (ok) *ok = false;
    return 0xfffd;
}

std::string encode(unsigned long c)
{
    std::string s;
    if (c > 0x10ffff || (c >= 0xd800 && c <= 0xdfff)) c = 0xfffd;
    if (c < 0x80) s += char(c);
    else if (c < 0x800) { s += char(0xc0 | (c >> 6)); s += char(0x80 | (c & 63)); }
    else if (c < 0x10000) { s += char(0xe0 | (c >> 12)); s += char(0x80 | ((c >> 6) & 63)); s += char(0x80 | (c & 63)); }
    else { s += char(0xf0 | (c >> 18)); s += char(0x80 | ((c >> 12) & 63)); s += char(0x80 | ((c >> 6) & 63)); s += char(0x80 | (c & 63)); }
    return s;
}

bool valid(const std::string &s)
{
    for (size_t i = 0; i < s.size();) { bool good; next(s, i, &good); if (!good) return false; }
    return true;
}

std::string clean(const std::string &s)
{
    std::string out;
    for (size_t i = 0; i < s.size();) out += encode(next(s, i));
    return out;
}

int cellwidth(unsigned long c)
{
#if !defined(_WIN32) && (defined(__unix__) || defined(__APPLE__))
    int result = wcwidth((wchar_t)c);
    if (result >= 0) return result;
#endif
    if (!c || c < 32 || (c >= 0x7f && c < 0xa0)) return 0;
    if ((c >= 0x300 && c <= 0x36f) || (c >= 0x1ab0 && c <= 0x1aff)
            || (c >= 0xfe00 && c <= 0xfe0f) || c == 0x200d) return 0;
    if (c >= 0x1100 && (c <= 0x115f || c == 0x2329 || c == 0x232a
            || (c >= 0x2e80 && c <= 0xa4cf) || (c >= 0xac00 && c <= 0xd7a3)
            || (c >= 0xf900 && c <= 0xfaff) || (c >= 0xfe10 && c <= 0xfe6f)
            || (c >= 0xff00 && c <= 0xff60) || (c >= 0x1f300 && c <= 0x1faff)
            || (c >= 0x20000 && c <= 0x3fffd))) return 2;
    return 1;
}

int width(const std::string &s)
{
    int columns = 0;
    for (size_t i = 0; i < s.size();) { unsigned long c = next(s, i); columns += c == '\t' ? 8 - columns % 8 : cellwidth(c); }
    return columns;
}

std::string prefix(const std::string &s, size_t bytes)
{
    size_t end = 0;
    for (size_t i = 0; i < s.size();) { next(s, i); if (i > bytes) break; end = i; }
    return s.substr(0, end);
}

std::string columns(const std::string &s, int limit)
{
    std::string out;
    int used = 0;
    for (size_t i = 0; i < s.size();) {
        unsigned long c = next(s, i);
        int cells = c == '\t' ? 8 - used % 8 : cellwidth(c);
        if (used + cells > limit) break;
        if (c == '\t') out.append(cells, ' ');
        else if (c >= 32 && !(c >= 0x7f && c < 0xa0)) out += encode(c);
        used += cells;
    }
    return out;
}

std::string ellipsize(const std::string &s, int limit, const std::string &marker)
{
    if (limit <= 0) return "";
    if (width(s) <= limit) return columns(s, limit);
    std::string tail = columns(marker, limit);
    return columns(s, limit - width(tail)) + tail;
}

std::string to_utf8(const std::string &s, TextEncoding encoding)
{
    if (encoding == TextUTF8) return clean(s);
    std::string out;
    for (size_t i = 0; i < s.size(); i++) {
        unsigned char c = s[i];
        out += encode(byte_to_unicode(c, encoding));
    }
    return out;
}

unsigned long byte_to_unicode(unsigned char c, TextEncoding encoding)
{
    return encoding == TextCP437 && c >= 128 ? cp437[c - 128] : c;
}

bool from_utf8(const std::string &s, TextEncoding encoding, std::string &out)
{
    if (!valid(s)) return false;
    if (encoding == TextUTF8) { out = s; return true; }
    out.clear();
    for (size_t i = 0; i < s.size();) {
        unsigned long c = next(s, i);
        if (c < 128 || (encoding == TextLatin1 && c <= 255)) out += char(c);
        else {
            int index = 0;
            while (index < 128 && cp437[index] != c) index++;
            if (encoding != TextCP437 || index == 128) return false;
            out += char(index + 128);
        }
    }
    return true;
}

std::wstring wide(const std::string &s)
{
    std::wstring out;
    for (size_t i = 0; i < s.size();) {
        unsigned long c = next(s, i);
#if WCHAR_MAX <= 0xffff
        if (c > 0xffff) { c -= 0x10000; out += wchar_t(0xd800 | (c >> 10)); out += wchar_t(0xdc00 | (c & 1023)); }
        else
#endif
            out += wchar_t(c);
    }
    return out;
}

std::vector<std::string> wrap(const std::string &text, int limit)
{
    std::vector<std::string> out;
    std::string s = clean(text);
    if (limit < 1) limit = 1;
    size_t start = 0;
    while (start < s.size()) {
        size_t i = start, end = start, space = std::string::npos;
        int cells = 0;
        while (i < s.size() && s[i] != '\n' && s[i] != '\r') {
            size_t before = i;
            unsigned long c = next(s, i);
            int n = c == '\t' ? 8 - cells % 8 : cellwidth(c);
            if (cells + n > limit && before > start) { i = before; break; }
            cells += n; end = i;
            if (c == ' ') space = before;
        }
        bool newline = i < s.size() && (s[i] == '\n' || s[i] == '\r');
        if (!newline && i < s.size() && space != std::string::npos && space > start) end = space;
        out.push_back(s.substr(start, end - start));
        start = end;
        if (newline) { if (s[start] == '\r') start++; if (start < s.size() && s[start] == '\n') start++; }
        else if (start < s.size() && s[start] == ' ') start++;
        if (end == i && !newline && i == s.size()) break;
    }
    return out;
}

std::string qwk_decode(const std::string &s, bool utf8)
{
    std::string out;
    for (size_t i = 0; i < s.size();) {
        unsigned char c = s[i];
        if (utf8 && c >= 128) {
            size_t end = i; bool good; next(s, end, &good);
            if (good) { out.append(s, i, end - i); i = end; continue; }
        }
        out += c == 0xe3 || c == '\r' ? '\n' : char(c ? c : ' ');
        if (c == '\r' && i + 1 < s.size() && s[i+1] == '\n') i++;
        i++;
    }
    return out;
}

std::string qwk_encode(const std::string &s, bool utf8, char terminator)
{
    if (!utf8) {
        // Legacy packets count bytes, including control characters and tabs.
        std::string out;
        size_t start = 0;
        while (start < s.size()) {
            size_t end = start, space = std::string::npos;
            while (end < s.size() && s[end] != '\n' && s[end] != '\r' && end-start < 80) {
                if (s[end] == ' ') space = end;
                end++;
            }
            bool newline = end < s.size() && (s[end] == '\n' || s[end] == '\r');
            if (!newline && end < s.size() && space != std::string::npos && space > start) end = space;
            out.append(s, start, end-start); out += terminator;
            start = end;
            if (newline) {
                if (s[start] == '\r') start++;
                if (start < s.size() && s[start] == '\n') start++;
            } else if (start < s.size() && s[start] == ' ') start++;
        }
        return out;
    }
    std::vector<std::string> lines = wrap(s, 80);
    std::string out;
    for (size_t i = 0; i < lines.size(); i++) {
        out += lines[i]; out += terminator;
    }
    return out;
}

std::string ConferenceModes::key(const std::string &bbs, int conference)
{
    std::string name = bbs;
    for (size_t i = 0; i < name.size(); i++) name[i] = char(toupper((unsigned char)name[i]));
    char number[32]; sprintf(number, "/%d", conference);
    return name + number;
}

bool ConferenceModes::configure(const std::string &rules)
{
    std::map<std::string, bool> parsed;
    size_t begin = 0;
    while (begin < rules.size()) {
        size_t end = rules.find(',', begin);
        if (end == std::string::npos) end = rules.size();
        std::string rule = rules.substr(begin, end - begin);
        size_t first = rule.find_first_not_of(" \t\r\n"), last = rule.find_last_not_of(" \t\r\n");
        if (first == std::string::npos) return false;
        rule = rule.substr(first, last - first + 1);
        size_t slash = rule.find('/');
        if (slash == std::string::npos || !slash || slash > 8 || slash + 1 == rule.size()) return false;
        for (size_t i = slash + 1; i < rule.size(); i++) if (!isdigit((unsigned char)rule[i])) return false;
        long number = strtol(rule.c_str() + slash + 1, 0, 10);
        if (number < 0 || number > 65535) return false;
        parsed[key(rule.substr(0, slash), int(number))] = true;
        begin = end + 1;
    }
    defaults.swap(parsed);
    return true;
}

bool ConferenceModes::enabled(const std::string &bbs, int conference) const
{
    std::string identity = key(bbs, conference);
    std::map<std::string, bool>::const_iterator found = overrides.find(identity);
    return found == overrides.end() ? defaults.find(identity) != defaults.end() : found->second;
}

bool ConferenceModes::toggle(const std::string &bbs, int conference)
{
    bool value = !enabled(bbs, conference);
    overrides[key(bbs, conference)] = value;
    return value;
}
}
