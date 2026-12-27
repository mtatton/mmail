#include "../mmail/textcodec.h"
#include "../mmail/msgmetadata.h"
#include <assert.h>
#include <locale.h>
#include <stdio.h>
#include <string.h>

struct MetadataBody {
    std::string text;
    bool hidden;
    MetadataBody *next;
    MetadataBody(const char *s, bool h = false) : text(s), hidden(h), next(0) {}
    const char *getText() { return text.data(); }
    long getLength() { return text.size(); }
    bool isHidden() { return hidden; }
};

int main(int argc, char **argv)
{
    setlocale(LC_ALL, "");
    if (argc > 1 && !strcmp(argv[1], "decode")) {
        std::string data; char buffer[4096]; size_t count;
        while ((count = fread(buffer, 1, sizeof buffer, stdin)) != 0) data.append(buffer, count);
        data = textcodec::qwk_decode(data, true);
        fwrite(data.data(), 1, data.size(), stdout);
        return 0;
    }
    MetadataBody first("\001CH"), second("RS: UTF-8 4\r\nX-Header: test\n", true),
        third(" MP> @CHRS: quoted\n@MSGIDish: body\nSEEN-BY: 423/81\nlast");
    first.next = &second; second.next = &third;
    std::vector<msgmetadata::Line> metadata = msgmetadata::read(&first);
    assert(metadata.size() == 6);
    assert(metadata[0].hidden && metadata[1].hidden);
    assert(!metadata[2].hidden && !metadata[3].hidden && metadata[4].hidden);
    assert(!metadata[5].newline && !metadata[5].hidden);
    assert(msgmetadata::display(metadata[0]) == "@CHRS: UTF-8 4");
    assert(msgmetadata::technical("@tZuTc 0200"));
    assert(!msgmetadata::technical("@CHRS"));
    assert(!msgmetadata::technical(" @CHRS: body"));
    assert(!msgmetadata::technical("SEEN-BY discussion"));
    MetadataBody padded("Header\n", true);
    padded.text.append(1, '\0'); padded.text += "unused padding";
    padded.next = &third;
    metadata = msgmetadata::read(&padded);
    assert(metadata.size() == 5 && metadata[0].text == "Header");
    assert(metadata[0].hidden && !metadata[1].hidden);
    const std::string sentence = "Příliš žluťoulinkatý kůň úpěl ďábelské ódy.";
    assert(textcodec::valid(sentence));
    assert(textcodec::clean(sentence) == sentence);
    assert(textcodec::width(sentence) == 43);
    assert(textcodec::valid(textcodec::prefix(sentence, 25)));
    assert(textcodec::prefix("Příliš", 2) == "P");
    assert(textcodec::columns("Příliš", 3) == "Pří");
    assert(textcodec::ellipsize("Příliš žluťoulinkatý", 20) == "Příliš žluťoulinkatý");
    assert(textcodec::ellipsize("Příliš žluťoulinkatýX", 20) == "Příliš žluťoulinkat…");
    assert(textcodec::ellipsize(std::string(39, 'A') + "ý", 40) == std::string(39, 'A') + "ý");
    assert(textcodec::ellipsize(std::string(39, 'A') + "ýX", 40) == std::string(39, 'A') + "…");
    assert(textcodec::ellipsize("あい", 2) == "…");
    assert(textcodec::ellipsize("abcdef", 4, "...") == "a...");
    assert(textcodec::ellipsize("abcdef", 0).empty());
    assert(textcodec::qwk_decode(textcodec::qwk_encode(sentence, true), true) == sentence + "\n");
    const std::string japanese = "あいうえお";
    assert(textcodec::qwk_decode(textcodec::qwk_encode(japanese, true), true) == japanese + "\n");
    assert(textcodec::qwk_encode(japanese, true, 12) == japanese + char(12));
    assert(textcodec::qwk_encode(std::string(80, char(0x85)), false) == std::string(80, char(0x85)) + char(0xe3));
    assert(textcodec::qwk_decode("a\r\nb\rc", true) == "a\nb\nc");
    assert(!textcodec::valid("\xc0\x80"));
    assert(!textcodec::valid("\xed\xa0\x80"));
    assert(!textcodec::valid("\xf4\x90\x80\x80"));
    assert(textcodec::clean("\xff") == "\xef\xbf\xbd");
    assert(textcodec::width("e\xcc\x81") == 1);
    assert(textcodec::width("界") == 2);
    std::string encoded;
    assert(!textcodec::from_utf8(sentence, TextCP437, encoded));
    assert(textcodec::from_utf8(sentence, TextUTF8, encoded) && encoded == sentence);
    for (int c = 0; c < 256; c++) {
        std::string byte(1, char(c)), unicode = textcodec::to_utf8(byte, TextCP437);
        assert(textcodec::from_utf8(unicode, TextCP437, encoded) && encoded == byte);
    }
    std::vector<std::string> lines = textcodec::wrap(sentence + sentence, 15);
    for (size_t i = 0; i < lines.size(); i++) {
        assert(textcodec::valid(lines[i])); assert(textcodec::width(lines[i]) <= 15);
    }
    textcodec::ConferenceModes modes;
    assert(modes.configure("INFOLINE/161, OTHER/42"));
    assert(modes.enabled("infoline", 161));
    assert(!modes.enabled("INFOLINE", 101));
    assert(!modes.enabled("OTHER", 161));
    assert(!modes.toggle("INFOLINE", 161));
    assert(modes.toggle("INFOLINE", 161));
    assert(!modes.configure("invalid"));
    assert(modes.enabled("INFOLINE", 161));
    textcodec::ConferenceModes restarted;
    assert(!restarted.enabled("INFOLINE", 161));
    assert(restarted.configure(""));
    puts("Text codec, CP437 round trips, malformed UTF-8, widths and conference-session tests passed");
}
