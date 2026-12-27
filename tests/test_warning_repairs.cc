/* Exercise production buffer and packet methods with sanitizers. GPL-3.0+. */
#include "../interfac/interfac.h"
#include "../mmail/qwk.h"
#include "../mmail/omen.h"
#include "../mmail/opx.h"
#include <cassert>
#include <stdexcept>
#include <climits>

// The linked sections need no UI; convert the production fatal error into a
// catchable error so invalid records can be checked without ending the harness.
void fatalError(const char *message) { throw std::runtime_error(message); }
char *mytmpnam() { return strdupplus("unused-test-draft"); }
bool isoConsole = false;

static void countedTerminalText()
{
    FILE *output = tmpfile(), *input = tmpfile(); assert(output && input);
    SCREEN *screen = newterm("xterm", output, input); assert(screen);
    {
        Win window(3, 20, 0, C_ANSIBACK);
        window.attrib(C_ANSIBACK);
        for (int length = 1; length <= 20; ++length) {
            char *bytes = new char[length];
            memset(bytes, 'A', length); // Deliberately counted, without a NUL.
            assert(window.put(0, 0, bytes, length) == length);
            delete[] bytes;
        }
        assert(window.put(0, 0, (const char *)0, 0) == 0);
    }
    endwin(); delscreen(screen); fclose(input); fclose(output);
}

static void taglines()
{
    tagline empty;
    assert(!empty.text[0]);
    for (int count = 0; count <= 100; ++count) {
        std::string input(count, 'X');
        tagline tag(input.c_str());
        assert(strlen(tag.text) == (size_t)(count < TAGLINE_LENGTH ? count : TAGLINE_LENGTH));
        assert(tag.text[TAGLINE_LENGTH] == 0);
    }
}

static void ansiLines()
{
    AnsiWindow::AnsiLine line;
    chtype source[4] = {'A' | A_BOLD, 'B' | A_BOLD, 'C' | A_BOLD, 'D' | A_BOLD};
    chtype out[6];
    line.pack(source, 4, 4);
    assert(line.isasc);
    out[0] = out[5] = 0x123456;
    assert(line.unpack(out + 1, 4) == 4);
    assert(out[0] == 0x123456 && out[5] == 0x123456);
    for (int i = 0; i < 4; ++i) assert(out[i + 1] == source[i]);
    source[2] = 'C' | A_REVERSE;
    line.pack(source, INT_MAX, 4);
    assert(!line.isasc);
    out[2] = 0x654321;
    assert(line.unpack(out, 2) == 2);
    assert(out[2] == 0x654321);
    assert(line.unpack(out, 6) == 4);
    assert(out[2] == source[2] && out[4] == (' ' | C_ANSIBACK));
    line.pack(source, -1, 4);
    assert(line.unpack(out, 4) == 0);
    for (int i = 0; i < 4; ++i) assert(out[i] == (' ' | C_ANSIBACK));
    line.pack(0, INT_MIN, -1);
    assert(line.unpack(0, 0) == 0);
}

static void pascalStrings()
{
    const int capacities[] = {9, 13, 21, 36, 51, 61, 71, 124};
    for (size_t i = 0; i < sizeof capacities / sizeof *capacities; ++i) {
        int capacity = capacities[i];
        std::vector<unsigned char> field(capacity, 'X');
        const int lengths[] = {0, capacity - 1, capacity, 255};
        for (int j = 0; j < 4; ++j) {
            field[0] = (unsigned char)lengths[j];
            bool rejected = false;
            try {
                char *value = opxpack::pstrget(&field[0], field.size());
                assert(strlen(value) == (size_t)lengths[j]);
                delete[] value;
            } catch (const std::runtime_error &) { rejected = true; }
            assert(rejected == (lengths[j] >= capacity));
        }
    }
}

static void omenRecords()
{
    FILE *file = tmpfile(); assert(file);
    omenrep::upl_omen reply("test-draft");
    assert(!reply.subject[0] && !reply.to[0]);
    memset(reply.subject, 'S', 72); reply.subject[72] = 0;
    memset(reply.to, 'T', 35); reply.to[35] = 0;
    reply.refnum = 0x12345678; reply.origArea = 42; reply.privat = true;
    reply.output(file);
    assert(ftell(file) == (long)sizeof(omenReplyRec));
    rewind(file);
    omenReplyRec record;
    assert(fread(&record, sizeof record, 1, file) == 1);
    assert(record.command == 0x11 && record.curboard == 42);
    assert(getshort(record.msghighnumber) == 0x1234 && getshort(record.msgnumber) == 0x5678);
    assert(record.sublen == 72 && record.tolen == 35);
    assert(!memcmp(record.subject, reply.subject, 72) && !memcmp(record.to, reply.to, 35));
    rewind(file);
    omenrep::upl_omen loaded("test-draft");
    assert(loaded.init(file));
    assert(strlen(loaded.subject) == 72 && strlen(loaded.to) == 35);
    assert(loaded.refnum == reply.refnum);
    for (int bad = 0; bad < 4; ++bad) {
        memset(&record, 0, sizeof record);
        if (bad == 0) record.sublen = 73;
        if (bad == 1) record.tolen = 36;
        if (bad == 2) record.aliaslen = 21;
        if (bad == 3) record.sublen = 255;
        rewind(file); assert(fwrite(&record, sizeof record, 1, file) == 1); rewind(file);
        bool rejected = false;
        try { loaded.init(file); } catch (const std::runtime_error &) { rejected = true; }
        assert(rejected);
    }
    fclose(file);
}

static void qwkFields()
{
    FILE *file = tmpfile(); assert(file);
    qheader header = qheader();
    header.msgnum = 161; header.refnum = 123;
    strcpy(header.date, "10-16-26 12:34");
    strcpy(header.to, "All"); strcpy(header.from, "Tester"); strcpy(header.subject, "Subject");
    header.output(file);
    unsigned char actual[128], expected[128];
    memset(expected, ' ', sizeof expected);
    memcpy(expected + 1, " 161   ", 7);
    memcpy(expected + 8, "10-16-26", 8); memcpy(expected + 16, "12:34", 5);
    memcpy(expected + 21, "All", 3); memcpy(expected + 46, "Tester", 6); memcpy(expected + 71, "Subject", 7);
    memcpy(expected + 108, " 123    ", 8); expected[122] = 0xe1; expected[123] = 161; expected[124] = 0;
    rewind(file); assert(fread(actual, 1, 128, file) == 128);
    assert(!memcmp(actual, expected, 128));
    header.msgnum = 65535; header.refnum = 99999999;
    rewind(file); header.output(file); rewind(file); assert(fread(actual, 1, 128, file) == 128);
    assert(!memcmp(actual + 108, "99999999", 8));
    assert(actual[123] == 255 && actual[124] == 255);
    const long badReferences[] = {-1, 100000000, LONG_MAX};
    for (size_t i = 0; i < sizeof badReferences / sizeof *badReferences; ++i) {
        header.refnum = badReferences[i];
        bool rejected = false;
        try { header.output(file); } catch (const std::runtime_error &) { rejected = true; }
        assert(rejected);
    }
    header.refnum = 0; header.msgnum = 65536;
    bool rejected = false;
    try { header.output(file); } catch (const std::runtime_error &) { rejected = true; }
    assert(rejected);
    header.msgnum = 161; header.fullSubject = "Příliš žluťoulinkatý kůň úpěl ďábelské ódy.";
    rewind(file); header.output(file, true); rewind(file); assert(fread(actual, 1, 128, file) == 128);
    assert(textcodec::valid(std::string((char *)actual + 71, 25)));
    fseek(file, 128, SEEK_SET); header.set_length(file, 0, 129);
    assert(ftell(file) == 256);
    fseek(file, 116, SEEK_SET); assert(fread(actual, 1, 6, file) == 6);
    assert(!memcmp(actual, "2     ", 6));
    header.set_length(file, 0, 999999L * 128);
    fseek(file, 116, SEEK_SET); assert(fread(actual, 1, 6, file) == 6);
    assert(!memcmp(actual, "999999", 6));
    rejected = false;
    try { header.set_length(file, 0, 1000000L * 128); } catch (const std::runtime_error &) { rejected = true; }
    assert(rejected);
    fclose(file);
}

int main()
{
    countedTerminalText(); taglines(); ansiLines(); pascalStrings(); omenRecords(); qwkFields();
    puts("Production tagline, ANSI bounds, OPX lengths, OMEN records and QWK wire-field checks passed");
}
