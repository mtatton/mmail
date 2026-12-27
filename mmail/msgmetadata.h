/* Message inspection shared by text and ANSI readers. GPL-3.0+. */
#ifndef MM_MSGMETADATA_H
#define MM_MSGMETADATA_H
#include <string>
#include <vector>
#include <ctype.h>

namespace msgmetadata {
struct Line {
    std::string text;
    bool hidden, newline;
    Line() : hidden(false), newline(false) {}
};

inline bool technical(const std::string &line)
{
    if (line.empty()) return false;
    if (line[0] == 1 || line.compare(0, 8, "SEEN-BY:") == 0) return true;
    if (line[0] != '@') return false;
    size_t end = 1;
    while (end < line.size() && line[end] != ':' &&
           !isspace(static_cast<unsigned char>(line[end]))) ++end;
    if (end == line.size()) return false;
    std::string name = line.substr(1, end-1);
    for (size_t i = 0; i < name.size(); ++i)
        name[i] = static_cast<char>(toupper(static_cast<unsigned char>(name[i])));
    static const char *names[] = {"MSGID", "REPLY", "PID", "TID", "TZUTC",
        "CHRS", "CHARSET", "INTL", "FMPT", "TOPT", "FLAGS", "PATH", "VIA"};
    for (size_t i = 0; i < sizeof names / sizeof names[0]; ++i)
        if (name == names[i]) return true;
    return false;
}

// Assemble physical lines before classification: a body block can end in
// the middle of a kludge name or a UTF-8 sequence. Keep section visibility.
template<class Body> std::vector<Line> read(Body *body)
{
    std::vector<Line> result;
    Line line;
    for (; body; body = body->next) {
        const char *text = body->getText();
        // Some legacy header sections count stripped CR bytes in their length.
        // Respect their C-string terminator as well as the allocation bound.
        for (long i = 0; i < body->getLength() && text[i]; ++i) {
            line.hidden = line.hidden || body->isHidden();
            if (text[i] == '\n') {
                if (!line.text.empty() && line.text[line.text.size()-1] == '\r')
                    line.text.erase(line.text.size()-1);
                line.hidden = line.hidden || technical(line.text);
                line.newline = true;
                result.push_back(line);
                line = Line();
            } else line.text += text[i];
        }
    }
    if (!line.text.empty()) {
        line.hidden = line.hidden || technical(line.text);
        result.push_back(line);
    }
    return result;
}

inline std::string display(const Line &line)
{
    if (!line.hidden) return line.text;
    std::string text = line.text, result;
    if (!text.empty() && text[0] == 1) text[0] = '@';
    for (size_t i = 0; i < text.size(); ++i) {
        unsigned char c = text[i];
        // Inspection must not execute ANSI escapes or embedded controls.
        if ((c < 32 && c != '\t') || c == 127) {
            result += '^'; result += c == 127 ? '?' : char(c + 64);
        } else result += char(c);
    }
    return result;
}
}
#endif
