/*
 * MultiMail offline mail reader
 * QWK

 Copyright 1997 John Zero <john@graphisoft.hu>
 Copyright 1997-2018 William McBrine <wmcbrine@gmail.com>
 Distributed under the GNU General Public License, version 3 or later. */

#include "qwk.h"
#include "compress.h"
#include <errno.h>

// QWK fields are space-padded bytes, not terminated C strings.
static void qnumber(char *field, size_t capacity, long value, bool leadingSpace)
{
    char digits[3 * sizeof(long) + 3];
    if (value < 0) fatalError("Negative QWK numeric field");
    sprintf(digits, "%ld", value);
    size_t length = strlen(digits);
    if (length > capacity) fatalError("QWK numeric field capacity exceeded");
    memset(field, ' ', capacity);
    memcpy(field + (leadingSpace && length < capacity ? 1 : 0), digits, length);
}

unsigned char *onecomp(unsigned char *p, char *dest, const char *comp)
{
    size_t len = strlen(comp);

    if (!strncasecmp((char *) p, comp, len)) {
        p += len;
        while (*p == ' ')
            p++;
        int x;
        for (x = 0; *p && (*p != '\n') && (x < 71); x++)
            dest[x] = *p++;
        dest[x] = '\0';

        // A long extension still occupies its complete line on disk.
        while (*p && *p != '\n') p++;

        while (*p == '\n')
            p++;
        return p;
    }
    return 0;
}

// -----------------------------------------------------------------
// The qheader methods
// -----------------------------------------------------------------

bool qheader::init(FILE *datFile)
{
    fullFrom.clear(); fullTo.clear(); fullSubject.clear();
    qwkmsg_header qh;
    char buf[9], *err;

    if (!fread(&qh, 1, sizeof qh, datFile))
        return false;

    getQfield(from, qh.from, 25);
    getQfield(to, qh.to, 25);
    getQfield(subject, qh.subject, 25);

    cropesp(from);
    cropesp(to);
    cropesp(subject);

    getQfield(date, qh.date, 8);
    date[2] = '-';
    date[5] = '-';        // To deal with some broken messages
    strcat(date, " ");

    getQfield(buf, qh.time, 5);
    strcat(date, buf);

    getQfield(buf, qh.refnum, 8);
    refnum = atol(buf);

    getQfield(buf, qh.msgnum, 7);
    cropesp(buf);
    msgnum = strtol(buf, &err, 10);
    if (*err)
        return false;    // bogus message

    getQfield(buf, qh.chunks, 6);
    msglen = (atol(buf) - 1) << 7;

    privat = (qh.status == '*') || (qh.status == '+');

    // Is this a block of net-status flags?
    netblock = !qh.status || (qh.status == '\xff');

    origArea = getshort(&qh.confLSB);

    return true;
}

// Just the fields needed for building the index:
bool qheader::init_short(FILE *datFile)
{
    qwkmsg_header qh;
    char buf[9], *err;
    long rawlen;

    if (!fread(&qh, 1, sizeof qh, datFile))
        return false;

    getQfield(to, qh.to, 25);

    cropesp(to);

    getQfield(buf, qh.chunks, 6);
    rawlen = strtol(buf, &err, 10);
    if ((*err && *err != ' ') || (rawlen < 2)) {
        netblock = true;    // bad header, keep scanning
        return true;
    }

    msglen = (rawlen - 1) << 7;

    // Is this a block of net-status flags?
    netblock = !qh.status || (qh.status == '\xff');

    origArea = getshort(&qh.confLSB);

    return true;
}

// Write the header to a file, except for the length:
void qheader::output(FILE *repFile, bool utf8)
{
    qwkmsg_header qh;
    memset(&qh, ' ', sizeof qh);

    if (msgnum > 65535) fatalError("QWK conference number exceeds 65535");
    qnumber(qh.msgnum, sizeof qh.msgnum, msgnum, true);

    putshort(&qh.confLSB, msgnum);

    if (refnum) {
        qnumber(qh.refnum, sizeof qh.refnum, refnum, true);
    }
    std::string toValue = fullTo.empty() ? to : fullTo;
    std::string fromValue = fullFrom.empty() ? from : fullFrom;
    std::string subjectValue = fullSubject.empty() ? subject : fullSubject;
    if (utf8) {
        toValue = textcodec::prefix(textcodec::clean(toValue), 25);
        fromValue = textcodec::prefix(textcodec::clean(fromValue), 25);
        subjectValue = textcodec::prefix(textcodec::clean(subjectValue), 25);
    } else {
        toValue = toValue.substr(0, 25); fromValue = fromValue.substr(0, 25); subjectValue = subjectValue.substr(0, 25);
    }
    memcpy(qh.to, toValue.data(), toValue.size());
    memcpy(qh.from, fromValue.data(), fromValue.size());
    memcpy(qh.subject, subjectValue.data(), subjectValue.size());

    qh.alive = (char) 0xE1;

    memcpy(qh.date, date, sizeof qh.date);
    memcpy(qh.time, date + 9, sizeof qh.time);

    if (privat)
        qh.status = '*';

    fwrite(&qh, 1, sizeof qh, repFile);
}

// Pad out with spaces, as necessary, and write the length to the header:
void qheader::set_length(FILE *repFile, long headerpos, long curpos)
{
    if (headerpos < 0 || curpos < headerpos) fatalError("Invalid QWK message offsets");
    long length = curpos - headerpos;
    long blocks = length / 128 + (length % 128 != 0);
    char field[6];
    qnumber(field, sizeof field, blocks, false);
    for (; (length & 0x7f); length++)
        fputc(' ', repFile);

    fseek(repFile, headerpos + CHUNK_OFFSET, SEEK_SET);
    fwrite(field, 1, sizeof field, repFile);
    fseek(repFile, headerpos + length, SEEK_SET);
}

// -----------------------------------------------------------------
// The QWK methods
// -----------------------------------------------------------------

qwkpack::qwkpack(mmail *mmA) : pktbase(mmA)
{
    qwke = !(!mm->workList->exists("toreader.ext"));

    readControlDat();
    readDoorId();
    if (qwke)
        readToReader();

    infile = mm->workList->ftryopen("messages.dat");
    if (!infile)
        fatalError("Could not open MESSAGES.DAT");

    readIndices();

    listBulletins((const char (*)[13]) newsfile, 1);
}

qwkpack::~qwkpack()
{
    cleanup();
}

bool qwkpack::supportsUtf8Area(int area)
{
    // Viewing also applies to read-only conferences; collections have no number.
    return area >= 0 && area < maxConf && areas[area].num >= 0;
}

bool qwkpack::isUtf8Area(int area)
{
    return supportsUtf8Area(area) &&
        mm->resourceObject->conferenceModes.enabled(packetBaseName, areas[area].num);
}

bool qwkpack::toggleUtf8Area(int area)
{
    if (!supportsUtf8Area(area)) return false;
    mm->resourceObject->conferenceModes.toggle(packetBaseName, areas[area].num);
    return true;
}

unsigned long qwkpack::MSBINtolong(unsigned const char *ms)
{
    return ((((unsigned long) ms[0] + ((unsigned long) ms[1] << 8) +
        ((unsigned long) ms[2] << 16)) | 0x800000L) >> (24 + 0x80 - ms[3]));
}

area_header *qwkpack::getNextArea()
{
    int cMsgNum = areas[ID].nummsgs;
    bool x = (areas[ID].num == -1);

    area_header *tmp = new area_header(mm, ID + 1, areas[ID].numA,
        areas[ID].name, (x ? "Letters addressed to you" : areas[ID].name),
        (greekqwk ? (x ? "GreekQWK personal" : "GreekQWK") : (qwke ? (x
        ? "QWKE personal" : "QWKE") : (x ? "QWK personal" : "QWK"))),
        areas[ID].attr | hasOffConfig | (cMsgNum ? ACTIVE : 0), cMsgNum,
        0, 25, qwke ? 72 : 25);

    ID++;
    return tmp;
}

bool qwkpack::isQWKE()
{
    return qwke;
}

bool qwkpack::isGreekQWK()
{
    return greekqwk;
}

bool qwkpack::externalIndex()
{
    const char *p;
    bool hasNdx;

    hasPers = !(!mm->workList->exists("personal.ndx"));

    p = mm->workList->exists(".ndx");
    hasNdx = !(!p);

    if (hasNdx) {
        struct {
            unsigned char MSB[4];
            unsigned char confnum;
        } ndx_rec;

        FILE *idxFile;

        if (!hasPers) {
            areas++;
            maxConf--;
        }

        // Store the size of the .DAT for future comparison as
        // a check against invalid .NDX entries.

        fseek(infile, 0, SEEK_END);
        unsigned long endpoint = (unsigned long) ftell(infile);
        if (endpoint > 128)
            endpoint -= 128;

        while (p) {
            int x, cMsgNum = 0;

            std::string fname(p);
            fname.resize(fname.size() - 4); // getNext(".ndx") guarantees this suffix.
            x = -2;
            if (!strcasecmp(fname.c_str(), "personal")) x = -1;
            else if (fname.find_first_not_of("0123456789") == std::string::npos) {
                char *end;
                errno = 0;
                long number = strtol(fname.c_str(), &end, 10);
                if (!errno && !*end && number <= 65535) x = (int)number;
                else hasNdx = false; // Invalid optional index: rebuild from MESSAGES.DAT.
            }
            if (x != -2) {
                x = getXNum(x);
                if (-1 == x)         // fname is a num but not a
                    hasNdx = false;  // valid conference
            }

            if (x >= 0) {
                if (body[x]) {
                    hasNdx = false; // Two filenames must not alias one conference.
                    break;
                }

                idxFile = mm->workList->ftryopen(p);
                if (idxFile) {
                    cMsgNum = mm->workList->getSize() / ndxRecLen;
                    body[x] = new bodytype[cMsgNum];
                    for (int y = 0; y < cMsgNum; y++) {
                        // If any .NDX entries appear corrupted, we're
                        // better off aborting this and using the new
                        // (purely .DAT-based) indexing method (in
                        // readIndices()).

                        if (!fread(&ndx_rec, ndxRecLen, 1, idxFile)) {
                            hasNdx = false;
                            break;
                        }
                        unsigned long temp = MSBINtolong(ndx_rec.MSB) << 7;

                        if ((temp < 256) || (temp > endpoint)) {
                            hasNdx = false;    // use other method
                            break;
                        } else
                            body[x][y].pointer = temp;
                    }
                    fclose(idxFile);
                }

                if (hasNdx) {
                    areas[x].nummsgs = cMsgNum;
                    numMsgs += cMsgNum;
                }
            }
            p = hasNdx ? mm->workList->getNext(".ndx") : 0;
        }

        if (!numMsgs) hasNdx = false;
        // Clean up after aborting

        if (!hasNdx) {
            if (!hasPers) {
                areas--;
                maxConf++;
            }
            for (int x = 0; x < maxConf; x++) {
                delete[] body[x];
                body[x] = 0;
                areas[x].nummsgs = 0;
            }
            numMsgs = 0;
        }
    }
    return hasNdx;
}

void qwkpack::readIndices()
{
    int x;

    body = new bodytype *[maxConf];

    for (x = 0; x < maxConf; x++) {
        body[x] = 0;
        areas[x].nummsgs = 0;
    }

    numMsgs = 0;

    if (mm->resourceObject->getInt(IgnoreNDX) || !externalIndex()) {
        ndx_fake base, *tmpndx = &base;

        long counter;
        int personal = 0;

        qheader qHead;

        fseek(infile, 128, SEEK_SET);
        while (qHead.init_short(infile))
            if (!qHead.netblock) {      // skip net-status flags
                counter = ftell(infile);
                x = getXNum(qHead.origArea);

                if (-1 != x) {
                    tmpndx->next = new ndx_fake;
                    tmpndx = tmpndx->next;

                    tmpndx->confnum = x;

                    if (!strcasecmp(qHead.to, LoginName) ||
                        (qwke && !strcasecmp(qHead.to, AliasName))) {

                        tmpndx->pers = true;
                        personal++;
                    } else
                        tmpndx->pers = false;

                    tmpndx->pointer = counter;
                    tmpndx->length = 0;    // temp

                    areas[x].nummsgs++;
                    numMsgs++;
                }

                fseek(infile, qHead.msglen, SEEK_CUR);
            }

        initBody(base.next, personal);
    }
}

letter_header *qwkpack::getNextLetter()
{
    static net_address nullNet;
    qheader q;
    unsigned long pos, rawpos;
    int areaID, letterID;

    rawpos = body[currentArea][currentLetter].pointer;
    pos = rawpos - 128;

    fseek(infile, pos, SEEK_SET);
    if (q.init(infile)) {
        if (areas[currentArea].num == -1) {
            areaID = getXNum(q.origArea);
            letterID = getYNum(areaID, rawpos);
        } else {
            areaID = currentArea;
            letterID = currentLetter;
        }
    } else
        areaID = letterID = -1;

    if ((-1 == areaID) || (-1 == letterID))
        return new letter_header(mm, "MESSAGES.DAT", "READING", "ERROR",
                                 "ERROR", 0, 0, 0, 0, 0, false, 0, this,
                                 nullNet, false);

    body[areaID][letterID].msgLength = q.msglen;

    currentLetter++;

    return new letter_header(mm, q.subject, q.to, q.from, q.date, 0,
        q.refnum, letterID, q.msgnum, areaID, q.privat, q.msglen, this,
        nullNet, !(!(areas[areaID].attr & LATINCHAR)));
}

void qwkpack::getblk(int area, long &offset, long blklen,
                     unsigned char *&p, unsigned char *&begin)
{
    int linebreak = greekqwk ? 12 : 227;

    for (long count = 0; count < blklen; count++) {
        int kar = fgetc(infile);

        if (!kar)
            kar = ' ';

        bool terminator = kar == linebreak;
        if (terminator && !greekqwk && isUtf8Area(area)) {
            long here = ftell(infile);
            int one = fgetc(infile), two = fgetc(infile);
            fseek(infile, here, SEEK_SET);
            if (one >= 0x80 && one <= 0xbf && two >= 0x80 && two <= 0xbf) terminator = false;
        }
        *p++ = terminator ? '\n' : kar;

        if (terminator) {
            begin = p;
            offset = ftell(infile);
        }
    }
}

static int headerByte(FILE *file, long end, bool unicode, bool greek)
{
    if (ftell(file) >= end) return EOF;
    int c = fgetc(file);
    if (!c) return ' ';
    if (c == '\r' || c == '\n' || (greek && c == 12)) return '\n';
    if (!greek && c == 227) {
        long here = ftell(file);
        bool continuation = false;
        if (unicode && here + 2 <= end) {
            int one = fgetc(file), two = fgetc(file);
            continuation = one >= 0x80 && one <= 0xbf && two >= 0x80 && two <= 0xbf;
            fseek(file, here, SEEK_SET);
        }
        if (!continuation) return '\n';
    }
    return c;
}

qwkpack::header_extensions qwkpack::readExtensions(long end, bool unicode)
{
    header_extensions result;
    long start = ftell(infile);
    for (;;) {
        long lineStart = ftell(infile);
        std::string key;
        int field = -1, c = EOF;
        bool wrapped = false;
        // Recognize the header before reading its value. An ordinary body
        // costs at most ten bytes here, regardless of its first line's length.
        while (key.size() < 10) {
            c = headerByte(infile, end, unicode, greekqwk);
            if (c == EOF || c == '\n') break;
            key += char(c);
            if (!strcasecmp(key.c_str(), "subject:") || !strcasecmp(key.c_str(), "title:")) field = 0;
            else if ((qwke || unicode) && !strcasecmp(key.c_str(), "to:")) field = 1;
            else if ((qwke || unicode) && !strcasecmp(key.c_str(), "from:")) field = 2;
            else if (key.size() > 1 && !strcasecmp(key.c_str() + 1, "@subject:")) {
                field = 0; wrapped = true;
            }
            if (field >= 0) break;
        }
        if (field < 0) {
            fseek(infile, lineStart, SEEK_SET);
            break;
        }
        std::string value;
        while ((c = headerByte(infile, end, unicode, greekqwk)) != EOF && c != '\n')
            value += char(c);
        size_t first = value.find_first_not_of(' ');
        value = first == std::string::npos ? "" : value.substr(first);
        if (wrapped && !value.empty()) {
            value.erase(value.size() - 1);
            while (!value.empty() && value[value.size()-1] == ' ') value.erase(value.size()-1);
        }
        result.present[field] = true;
        result.fields[field] = unicode ? value : value.substr(0, 71);
        // QWKE allows the blank line after its leading headers to be omitted.
        while (c == '\n') c = headerByte(infile, end, unicode, greekqwk);
        if (c != EOF) fseek(infile, -1, SEEK_CUR);
    }
    result.skip = ftell(infile) - start;
    return result;
}

qwkpack::header_metadata &qwkpack::metadata(int area, int letter)
{
    std::pair<int, int> key(area, letter);
    std::map<std::pair<int, int>, header_metadata>::iterator found = headers.find(key);
    if (found != headers.end()) return found->second;
    header_metadata result;
    long position = ftell(infile), start = body[area][letter].pointer;
    fseek(infile, start - 128, SEEK_SET);
    result.valid = result.fixed.init(infile);
    fseek(infile, 0, SEEK_END);
    long available = ftell(infile) - start;
    long length = 0;
    if (result.valid && result.fixed.msglen > 0 && available > 0)
        length = result.fixed.msglen < available ? result.fixed.msglen : available;
    for (int mode = 0; mode < 2; ++mode) {
        fseek(infile, start, SEEK_SET);
        result.modes[mode] = readExtensions(start + length, mode != 0);
    }
    fseek(infile, position, SEEK_SET);
    return headers.insert(std::make_pair(key, result)).first->second;
}

void qwkpack::refreshHeader(letter_header &mhead)
{
    int area = mhead.getAreaID() - 1;
    if (!supportsUtf8Area(area) || mhead.getLetterID() < 0 || mhead.getLetterID() >= areas[area].nummsgs) return;
    header_metadata &raw = metadata(area, mhead.getLetterID());
    if (!raw.valid) return;
    bool unicode = isUtf8Area(area);
    header_extensions &ext = raw.modes[unicode ? 1 : 0];
    const char *fixed[] = {raw.fixed.subject, raw.fixed.to, raw.fixed.from};
    std::string fields[3];
    for (int i = 0; i < 3; ++i) {
        if (ext.present[i]) fields[i] = unicode ? textcodec::clean(ext.fields[i]) : ext.fields[i];
        else {
            char decoded[sizeof raw.fixed.subject];
            headdec(fixed[i], mm->resourceObject->get(outCharset), decoded);
            fields[i] = decoded;
        }
    }
    mhead.changeSubject(fields[0].c_str());
    mhead.changeTo(fields[1].c_str());
    mhead.changeFrom(fields[2].c_str());
    mhead.setLatin(!(!(areas[area].attr & LATINCHAR)));
}

void qwkpack::postfirstblk(unsigned char *&p, letter_header &mhead)
{
    refreshHeader(mhead);
    int area = mhead.getAreaID() - 1;
    if (!supportsUtf8Area(area) || mhead.getLetterID() < 0 || mhead.getLetterID() >= areas[area].nummsgs) return;
    header_extensions &ext = metadata(area, mhead.getLetterID()).modes[isUtf8Area(area) ? 1 : 0];
    // getBody strips trailing padding before this hook. An all-header message
    // can therefore have fewer bytes left than the packet prefix length.
    size_t available = strlen((char *)p);
    p += ext.skip < (long)available ? ext.skip : available;
}

void qwkpack::endproc(letter_header &mhead)
{
    // Change to Latin character set, if necessary:
    checkLatin(mhead);
}

void qwkpack::readControlDat()
{
    char *p, *q;

    infile = mm->workList->ftryopen("control.dat");
    if (!infile)
        fatalError("Could not open CONTROL.DAT");

    BBSName = strdupplus(nextLine());           // 1: BBS name
    nextLine();                                 // 2: city/state
    nextLine();                                 // 3: phone#

    q = nextLine();                             // 4: sysop's name
    size_t slen = strlen(q);
    if (slen > 6) {
        p = q + slen - 5;
        if (!strcasecmp(p, "Sysop")) {
            if (*--p == ' ')
                p--;
            if (*p == ',')
                *p = '\0';
        }
    }
    SysOpName = strdupplus(q);

    q = nextLine();                             // 5: doorserno, BBSid
    strtok(q, ",");
    p = strtok(0, " ");
    strncpy(packetBaseName, p, 8);
    packetBaseName[8] = '\0';

    nextLine();                                 // 6: time & date

    p = nextLine();                             // 7: user's name
    cropesp(p);
    LoginName = strdupplus(p);
    AliasName = strdupplus(p);

    nextLine();                                 // 8: blank/any
    nextLine();                                 // 9: anything
    nextLine();                                 // 10: # messages (unreliable)
    maxConf = atoi(nextLine()) + 2;             // 11: Max conf #

    areas = new AREAs[maxConf];

    areas[0].num = -1;
    strcpy(areas[0].numA, "PERS");
    areas[0].name = strdupplus("PERSONAL");
    areas[0].attr = PUBLIC | PRIVATE | COLLECTION;

    int c;
    for (c = 1; c < maxConf; c++) {
        areas[c].num = atoi(nextLine());              // conf #
        sprintf(areas[c].numA, "%d", areas[c].num);
        areas[c].name = strdupplus(nextLine());       // conf name
        areas[c].attr = PUBLIC | PRIVATE;
    }

    hello = strdupplus(nextLine());
    strncpy(newsfile[0], nextLine(), 12);
    goodbye = strdupplus(nextLine());

    fclose(infile);
}

void qwkpack::readDoorId()
{
    bool hasAdd = false, hasDrop = false;

    if (!qwke)
        strcpy(controlname, "QMAIL");

    greekqwk = false;

    infile = mm->workList->ftryopen("door.id");
    if (infile) {
        const char *s;
        char tmp[80], *t;

        t = strdupplus(nextLine());     // DOOR =
        s = nextLine();                 // VERSION =
        sprintf(tmp, "%s %s", strchr(t, '=') + 2, strchr(s, '=') + 2);
        delete[] t;
        DoorProg = strdupplus(tmp);

        s = nextLine();                 // SYSTEM =
        BBSProg = strdupplus(strchr(s, '=') + 2);

        while (!feof(infile)) {
            s = nextLine();
            if (!strcasecmp(s, "CONTROLTYPE = ADD"))
                hasAdd = true;
            else
                if (!strcasecmp(s, "CONTROLTYPE = DROP"))
                    hasDrop = true;
                else
                    if (!strncasecmp(s, "CONTROLNAME", 11))
                        sprintf(controlname, "%.25s", s + 14);
                    else
                        if (!strcasecmp(s, "GREEKQWK"))
                            greekqwk = true;
        }
        fclose(infile);
    }
    if (!qwke)
        hasOffConfig = (hasAdd && hasDrop) ? OFFCONFIG : 0;
}

// Read the QWKE file TOREADER.EXT
void qwkpack::readToReader()
{
    char *s;
    int cnum;
    unsigned long attr;

    hasOffConfig = OFFCONFIG;

    infile = mm->workList->ftryopen("toreader.ext");
    if (infile) {
        while (!feof(infile)) {
            s = nextLine();

            if (!strncasecmp(s, "area ", 5)) {
                if (sscanf(s + 5, "%d %s", &cnum, s) == 2) {

                    attr = SUBKNOWN;

                    // If a group is marked subscribed:
                    if (strchr(s, 'a'))
                        attr |= ACTIVE;
                    else
                        if (strchr(s, 'p'))
                            attr |= (ACTIVE | PERSONLY);
                        else
                            if (strchr(s, 'g'))
                                attr |= (ACTIVE | PERSALL);

                    // "Handles" or "Anonymous":
                    if (strchr(s, 'H') || strchr(s, 'A'))
                        attr |= ALIAS;

                    // Public-only/Private-only:
                    if (strchr(s, 'P'))
                        attr |= PRIVATE;
                    else
                        if (strchr(s, 'O'))
                            attr |= PUBLIC;
                        else
                            attr |= (PUBLIC | PRIVATE);

                    // Read-only:
                    if (strchr(s, 'R'))
                        attr |= READONLY;

                    /* Set character set to Latin-1 for Internet or
                       Usenet areas -- but is this the right thing here? */

                    if (strchr(s, 'U') || strchr(s, 'I'))
                        attr |= LATINCHAR;

                    if (strchr(s, 'E'))
                        attr |= ECHOAREA;

                    areas[getXNum(cnum)].attr = attr;
                }
            } else
                if (!strncasecmp(s, "alias ", 6)) {
                    cropesp(s);
                    delete[] AliasName;
                    AliasName = strdupplus(s + 6);
                }
        }
        fclose(infile);
    }
}

const char *qwkpack::ctrlName()
{
    return controlname;
}

// -----------------------------------------------------------------
// The QWK reply methods
// -----------------------------------------------------------------

qwkreply::upl_qwk::upl_qwk(const char *name) : pktreply::upl_base(name)
{
    qHead = qheader();
}

qwkreply::qwkreply(mmail *mmA, specific_driver *baseClassA) :
    pktreply(mmA, baseClassA)
{
    qwke = ((qwkpack *) baseClass)->isQWKE();
    greekqwk = ((qwkpack *) baseClass)->isGreekQWK();
}

qwkreply::~qwkreply()
{
}

bool qwkreply::getRep1(FILE *rep, upl_qwk *l)
{
    if (!l->qHead.init(rep)) return false;
    std::string raw(l->qHead.msglen, ' ');
    if (!raw.empty() && fread(&raw[0], 1, raw.size(), rep) != raw.size()) return false;
    int area = baseClass->getXNum((int)l->qHead.msgnum);
    bool unicode = baseClass->isUtf8Area(area);
    std::string body;
    if (greekqwk) {
        body = raw;
        for (size_t i = 0; i < body.size(); i++) if (body[i] == 12) body[i] = '\n';
    } else body = textcodec::qwk_decode(raw, unicode);
    l->qHead.fullFrom = l->qHead.from;
    l->qHead.fullTo = l->qHead.to;
    l->qHead.fullSubject = l->qHead.subject;
    for (;;) {
        const char *names[] = {"subject:", "to:", "from:"};
        bool found = false;
        for (int field = 0; field < 3; field++) {
            size_t length = strlen(names[field]);
            if (!strncasecmp(body.c_str(), names[field], length)) {
                size_t end = body.find('\n');
                if (end == std::string::npos) end = body.size();
                size_t start = body.find_first_not_of(" ", length);
                if (start == std::string::npos || start > end) start = end;
                std::string value = body.substr(start, end - start);
                if (!field) l->qHead.fullSubject = value;
                else if (field == 1) l->qHead.fullTo = value;
                else l->qHead.fullFrom = value;
                body.erase(0, end < body.size() ? end + 1 : end);
                while (!body.empty() && body[0] == '\n') body.erase(0, 1);
                found = true; break;
            }
        }
        if (!found) break;
    }
    while (!body.empty() && (body[body.size()-1] == ' ' || body[body.size()-1] == '\n')) body.erase(body.size()-1);
    FILE *file = fopen(l->fname, "wb");
    if (!file) return false;
    bool written = fwrite(body.data(), 1, body.size(), file) == body.size();
    if (fclose(file) || !written) return false;
    l->qHead.msglen = l->msglen = body.size();
    return true;
}

void qwkreply::getReplies(FILE *repFile)
{
    fseek(repFile, 128, SEEK_SET);

    noOfLetters = 0;

    upl_qwk baseUplList, *currUplList = &baseUplList;

    while (!feof(repFile)) {
        currUplList->nextRecord = new upl_qwk;
        currUplList = (upl_qwk *) currUplList->nextRecord;
        if (!getRep1(repFile, currUplList)) {
            delete currUplList;
            break;
        }
        noOfLetters++;
    }
    uplListHead = baseUplList.nextRecord;
}

area_header *qwkreply::getNextArea()
{
    return new area_header(mm, 0, "REPLY", "REPLIES",
        "Letters written by you", (greekqwk ? "GreekQWK replies" :
        (qwke ? "QWKE replies" : "QWK replies")),
        (COLLECTION | REPLYAREA | ACTIVE | PUBLIC | PRIVATE),
        noOfLetters, 0, 25, qwke ? 72 : 25);
}

letter_header *qwkreply::getNextLetter()
{
    static net_address nullNet;
    upl_qwk *current = (upl_qwk *) uplListCurrent;

    int area = ((qwkpack *) baseClass)->
        getXNum((int) current->qHead.msgnum) + 1;

    letter_header *newLetter = new letter_header(mm,
        (current->qHead.fullSubject.empty() ? current->qHead.subject : current->qHead.fullSubject.c_str()),
        (current->qHead.fullTo.empty() ? current->qHead.to : current->qHead.fullTo.c_str()),
        (current->qHead.fullFrom.empty() ? current->qHead.from : current->qHead.fullFrom.c_str()),
        current->qHead.date, 0, current->qHead.refnum, currentLetter,
        currentLetter, area, current->qHead.privat,
        current->qHead.msglen, this, nullNet, mm->areaList->isLatin(area));

    currentLetter++;
    uplListCurrent = uplListCurrent->nextRecord;
    return newLetter;
}

void qwkreply::enterLetter(letter_header &newLetter,
                           const char *newLetterFileName, long length)
{
    // Specify the format separately from strftime() to suppress
    // GCC's Y2K warning:
    const char *datefmt_qwk = "%m-%d-%y %H:%M";

    upl_qwk *newList = new upl_qwk(newLetterFileName);

    newList->qHead.fullSubject = newLetter.getSubject();
    newList->qHead.fullFrom = newLetter.getFrom();
    newList->qHead.fullTo = newLetter.getTo();
    memset(newList->qHead.subject, 0, sizeof newList->qHead.subject);
    memset(newList->qHead.from, 0, sizeof newList->qHead.from);
    memset(newList->qHead.to, 0, sizeof newList->qHead.to);
    strncpy(newList->qHead.subject, newLetter.getSubject(), 71);
    strncpy(newList->qHead.from, newLetter.getFrom(), 25);
    strncpy(newList->qHead.to, newLetter.getTo(), 25);

    newList->qHead.msgnum = atol(mm->areaList->getShortName());
    newList->qHead.privat = newLetter.getPrivate();
    newList->qHead.refnum = newLetter.getReplyTo();

    time_t now = time(0);
    strftime(newList->qHead.date, 15, datefmt_qwk, localtime(&now));

    newList->qHead.msglen = newList->msglen = length;

    addUpl(newList);
}

void qwkreply::addRep1(FILE *rep, upl_base *node, int)
{
    FILE *replyFile;
    upl_qwk *l = (upl_qwk *) node;
    char linebreak = greekqwk ? ((char) 12) : ((char) 227);

    long headerpos = ftell(rep);
    bool unicode = baseClass->isUtf8Area(baseClass->getXNum((int)l->qHead.msgnum));
    l->qHead.output(rep, unicode);
    std::string fields[] = {
        l->qHead.fullTo.empty() ? l->qHead.to : l->qHead.fullTo,
        l->qHead.fullFrom.empty() ? l->qHead.from : l->qHead.fullFrom,
        l->qHead.fullSubject.empty() ? l->qHead.subject : l->qHead.fullSubject};
    const char *names[] = {"To: ", "From: ", "Subject: "};
    bool extended = false;
    for (int field = 0; field < 3; field++) {
        if (fields[field].size() > 25 && (qwke || field == 2)) {
            fprintf(rep, "%s%s%c", names[field], fields[field].c_str(), linebreak);
            extended = true;
        }
    }
    if (extended) fputc(linebreak, rep);
    if (unicode) fprintf(rep, "\001CHRS: UTF-8 4%c", linebreak);
    replyFile = fopen(l->fname, "rb");
    if (replyFile) {
        std::string body; char buffer[4096]; size_t length;
        while ((length = fread(buffer, 1, sizeof buffer, replyFile)) != 0) body.append(buffer, length);
        fclose(replyFile);
        std::string encoded = textcodec::qwk_encode(body, unicode, linebreak);
        fwrite(encoded.data(), 1, encoded.size(), rep);
    }

    fputc(linebreak, rep);

    long curpos = ftell(rep);
    l->qHead.set_length(rep, headerpos, curpos);
}

void qwkreply::addHeader(FILE *repFile)
{
    char tmp[129];
    sprintf(tmp, "%-128s", baseClass->getBaseName());
    fwrite(tmp, 128, 1, repFile);
}

void qwkreply::repFileName()
{
    int x;
    const char *basename = baseClass->getBaseName();

    for (x = 0; basename[x]; x++) {
        replyPacketName[x] = tolower(basename[x]);
        replyInnerName[x] = toupper(basename[x]);
    }
    strcpy(replyPacketName + x, ".rep");
    strcpy(replyInnerName + x, ".MSG");
}

const char *qwkreply::repTemplate(bool offres)
{
    static char buff[30];

    sprintf(buff, (offres && qwke) ? "%s TODOOR.EXT" : "%s", replyInnerName);

    return buff;
}

bool qwkreply::getOffConfig()
{
    bool status = false;

    if (qwke) {
        FILE *olc;

        upWorkList = new file_list(mm->resourceObject->get(UpWorkDir));

        olc = upWorkList->ftryopen("todoor.ext");
        if (olc) {
            char line[128], mode;
            int areaQWK, areaNo;

            while (!feof(olc)) {
                myfgets(line, sizeof line, olc);
                if (sscanf(line, "AREA %d %c", &areaQWK, &mode) == 2) {
                    areaNo = ((qwkpack *) baseClass)->getXNum(areaQWK) + 1;
                    mm->areaList->gotoArea(areaNo);
                    if (mode == 'D')
                        mm->areaList->Drop();
                    else
                        mm->areaList->Add();
                }
            }
            fclose(olc);
            upWorkList->kill();

            status = true;
        }
        delete upWorkList;
    }
    return status;
}

bool qwkreply::makeOffConfig()
{
    FILE *todoor = 0;    // warning suppression
    net_address bogus;
    letter_header *ctrlMsg;
    const char *myname = 0, *ctrlName = 0;

    if (qwke) {
        todoor = fopen("TODOOR.EXT", "wb");
        if (!todoor)
            return false;
    } else {
        myname = baseClass->getLoginName();
        ctrlName = ((qwkpack *) baseClass)->ctrlName();
    }

    int oldarea = mm->areaList->getAreaNo();

    int maxareas = mm->areaList->noOfAreas();
    for (int areaNo = 0; areaNo < maxareas; areaNo++) {
        mm->areaList->gotoArea(areaNo);
        unsigned long attrib = mm->areaList->getType();

        if (attrib & (ADDED | DROPPED)) {
            if (qwke)
                fprintf(todoor, "AREA %s %c\r\n",
                        mm->areaList->getShortName(), (attrib & ADDED) ?
                        ((attrib & PERSONLY) ? 'p' : ((attrib & PERSALL)
                        ? 'g' : 'a')) : 'D');
            else {
                ctrlMsg = new letter_header(mm, (attrib & ADDED) ?
                          "ADD" : "DROP", ctrlName, myname, "", 0, 0, 0,
                          0, areaNo, false, 0, this, bogus, false);

                enterLetter(*ctrlMsg, "", 0);

                delete ctrlMsg;

                if (attrib & ADDED)
                    mm->areaList->Drop();
                else
                    mm->areaList->Add();
            }
        }
    }
    mm->areaList->gotoArea(oldarea);

    if (qwke)
        fclose(todoor);
    else
        mm->areaList->refreshArea();

    return true;
}
