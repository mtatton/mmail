/* Unicode text boundaries and conference-local encoding choices. GPL-3.0+. */
#ifndef MM_TEXTCODEC_H
#define MM_TEXTCODEC_H
#include <string>
#include <vector>
#include <map>

enum TextEncoding { TextCP437, TextLatin1, TextUTF8 };

namespace textcodec {
unsigned long next(const std::string &, size_t &, bool * = 0);
std::string encode(unsigned long);
bool valid(const std::string &);
std::string clean(const std::string &);
unsigned long byte_to_unicode(unsigned char, TextEncoding);
int cellwidth(unsigned long);
int width(const std::string &);
std::string prefix(const std::string &, size_t);
std::string columns(const std::string &, int);
std::string ellipsize(const std::string &, int, const std::string & = "\xe2\x80\xa6");
std::string to_utf8(const std::string &, TextEncoding);
bool from_utf8(const std::string &, TextEncoding, std::string &);
std::wstring wide(const std::string &);
std::vector<std::string> wrap(const std::string &, int);
std::string qwk_decode(const std::string &, bool);
std::string qwk_encode(const std::string &, bool, char = char(0xe3));

class ConferenceModes {
    std::map<std::string, bool> defaults, overrides;
    static std::string key(const std::string &, int);
 public:
    bool configure(const std::string &);
    bool enabled(const std::string &, int) const;
    bool toggle(const std::string &, int);
};
}
#endif
